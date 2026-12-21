"""Keeps looking for alpha until two strategies pass, one experiment at a time, without a person in the loop.

    python3 scripts/ai/alpha_hunt.py          # one step: start the next experiment, or audit a candidate (the timer runs this)
    python3 scripts/ai/alpha_hunt.py status   # what has been tried, found and spent

Codex (role quant) and Antigravity (role research) take turns picking and running experiments, each in a chat of its
own. A candidate is audited by the other of the two, then by a Claude worker once the Claude budget allows; it waits
for a later week otherwise, while new experiments go on. It counts as alpha only when both audits pass.

Limits, checked before every step:
- Claude: the user shares the account with work. The hunt may spend at most CLAUDE_SHARE points of the weekly limit,
  measured as the rise of `claude -p /usage` across its own Claude steps. Only candidate audits use Claude.
- Codex: no new experiment once its weekly limit is CODEX_STOP percent used.
- Antigravity: none once AGY_STOP percent of its current quota window is used (the language server's GetUserStatus,
  the least remaining model counts). Its quota resets within hours, not weekly.
- No step on weekdays from 06:30 to 16:30 KST, so the trading processes keep the machine to themselves.

State lives outside git in /root/stockpilot-research/alpha-hunt: state.json, ledger.md, ideas.md, runs/.
"""
import fcntl
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
MAIN = Path("/root/stockpilot")
RESEARCH = Path("/root/stockpilot-research")
HUNT = RESEARCH / "alpha-hunt"
STATE = HUNT / "state.json"
LEDGER = HUNT / "ledger.md"
IDEAS = HUNT / "ideas.md"
DOC = MAIN / "연구-알파 자동 탐색.md"
TEAM = [sys.executable, str(MAIN / "scripts/ai/team.py")]
COMMON = HUNT / "common.txt"

GOAL = 2
CLAUDE_SHARE = 10.0  # points of the weekly Claude limit the hunt may use
CLAUDE_AUDIT_COST = 3.0  # what one audit is assumed to use when deciding whether it still fits
CODEX_STOP = 50.0
AGY_STOP = 70.0
# Who runs an experiment, and who audits what the other wrote.
RUNNERS = {"codex": "quant", "antigravity": "research"}
AUDITORS = {"codex": ("research", "antigravity"), "antigravity": ("adversarial-review", "codex")}
# An experiment can run for an hour or two: none starts after 06:30 on a weekday, so none is still running at the open.
QUIET = ("06:30", "16:30")
# How long to wait for an experiment that the AI left running in the background.
WAIT_MINUTES = 180


def now() -> datetime:
    return datetime.now(KST)


def load() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"found": [], "experiments": [], "claude": {"week": "", "spent": 0.0}, "stopped": False}


def save(state: dict) -> None:
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1))


def claude_week() -> tuple[str, float] | None:
    """(the reset of the current week, percent used) from the CLI, or None when it can not be read."""
    try:
        out = subprocess.run(["claude", "-p", "/usage"], capture_output=True, text=True, timeout=120, cwd="/tmp").stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"Current week \(all models\): (\d+(?:\.\d+)?)% used.*?resets ([^\n(]+)", out)
    return (found.group(2).strip(), float(found.group(1))) if found else None


def codex_used() -> float:
    """The share of the weekly Codex limit used, from the newest session log."""
    logs = sorted((Path.home() / ".codex" / "sessions").glob("**/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime)
    for log in reversed(logs[-5:]):
        for line in reversed(log.read_text(errors="replace").splitlines()):
            if '"rate_limits"' in line:
                try:
                    limits = json.loads(line).get("payload", {}).get("rate_limits") or {}
                except ValueError:
                    continue
                for window in (limits.get("secondary"), limits.get("primary")):
                    if window and window.get("window_minutes", 0) >= 10080 and window.get("used_percent") is not None:
                        return float(window["used_percent"])
    return 0.0


def agy_used() -> float:
    """The share of Antigravity's current quota window used, for the model with the least left. 100 when unreadable."""
    try:
        sys.path.insert(0, str(MAIN / "scripts/ai"))
        import team as team_tool
        import urllib.request
        env = team_tool.agy_env()
        request = urllib.request.Request(f"http://{env['ANTIGRAVITY_LS_ADDRESS']}/exa.language_server_pb.LanguageServerService/GetUserStatus",
                                         data=b'{"metadata":{}}', method="POST",
                                         headers={"Content-Type": "application/json", "Connect-Protocol-Version": "1",
                                                  "X-Codeium-Csrf-Token": env["ANTIGRAVITY_CSRF_TOKEN"]})
        status = json.loads(urllib.request.urlopen(request, timeout=15).read()).get("userStatus", {})
        left = [float((c.get("quotaInfo") or {}).get("remainingFraction", 1))
                for c in (status.get("cascadeModelConfigData") or {}).get("clientModelConfigs") or []]
        return round((1 - min(left)) * 100, 1) if left else 100.0
    except (Exception, SystemExit):  # noqa: BLE001 - Antigravity not running counts as no room
        return 100.0


def room() -> dict[str, float]:
    """Each experiment runner's use of its limit, and whether it still has room."""
    return {"codex": codex_used(), "antigravity": agy_used()}


def has_room(ai: str, used: float) -> bool:
    return used < (CODEX_STOP if ai == "codex" else AGY_STOP)


def quiet_now(moment: datetime) -> bool:
    return moment.weekday() < 5 and QUIET[0] <= moment.strftime("%H:%M") < QUIET[1]


def next_id() -> str:
    numbers = [int(m.group(1)) for p in RESEARCH.iterdir() if (m := re.match(r"\d{8}-H(\d+)-", p.name))]
    return f"H{max(numbers, default=0) + 1}"


def team(role: str, chat: str, prompt: str, log: Path) -> str:
    """Runs one turn of a team chat and returns its answer text."""
    with log.open("w") as out:
        subprocess.run([*TEAM, "run", role, prompt, "--chat", chat], stdout=out, stderr=subprocess.STDOUT, cwd=MAIN, stdin=subprocess.DEVNULL)
    text = log.read_text(errors="replace")
    return text.split(" answer (", 1)[-1]


def summary_of(folder: Path) -> dict:
    try:
        return json.loads((folder / "summary.json").read_text())
    except (OSError, ValueError):
        return {}


def headline(folder: Path) -> str:
    """The first sentence of a report, when the AI gave no result line."""
    try:
        lines = [l.strip(" *#") for l in (folder / "report.md").read_text().splitlines() if l.strip() and not l.startswith("#")]
    except OSError:
        return ""
    return (lines[0][:160] if lines else "")


def reconcile(state: dict) -> None:
    """An experiment marked error whose summary.json came later takes the status the summary gives."""
    for e in state["experiments"]:
        if e["status"] == "error" and (result := summary_of(Path(e["folder"]))).get("status"):
            e.update(status="audit" if result["status"] == "candidate" else result["status"], line=e.get("line") or headline(Path(e["folder"])))
            note(f"- {e['id']} {e['status']} ({e.get('author', 'codex')}, 늦게 확인): {e['line']} ({e['folder']})")


def note(line: str) -> None:
    with LEDGER.open("a") as out:
        out.write(line.rstrip() + "\n")


def experiment(state: dict, ai: str) -> None:
    hid = next_id()
    folder = RESEARCH / f"{now():%Y%m%d}-{hid}-{ai}"
    chat = f"hunt-{hid.lower()}"
    role = RUNNERS[ai]
    prompt = f"""알파 자동 탐색의 실험 {hid}. 사람의 지시 없이 다음 실험 하나를 골라 사전 등록하고 실행한다.
작업 폴더: {folder}/ (cd {RESEARCH} 에서 bash tools/new_experiment.sh {hid} {ai} 로 만든다. 폴더 이름의 날짜가 다르면 만들어진 폴더를 쓴다.)
코드는 {RESEARCH}/.venv 의 Python으로 실행하고, 결과는 summary.json, report.md, 근거 csv로 남긴다. 실행이 길면 nice -n 15 로 돌리고 끝날 때까지 기다린 뒤 보고한다.

1. 먼저 읽는다: {LEDGER} (지금까지의 자동 탐색 결과), {IDEAS} (아이디어 목록과 규칙), 저장소 루트의 연구-*.md 문서 제목과 결론(이미 기각한 것), /root/stockpilot/멀티 AI 퀀트 연구 가이드.md.
2. 아이디어 목록에서 아직 하지 않은 것 가운데 가장 유망한 하나를 고르거나, 결과에서 새로 떠오른 가설을 하나 만든다. 이미 기각한 것과 사실상 같은 시험은 하지 않는다. 고른 이유를 hypothesis.md 첫머리에 적는다.
3. 사전 등록 뒤 실행하고, summary.json(research_common.summary)의 status를 candidate, rejected, hold 중 하나로 정한다. candidate는 아래 공통 기각 기준을 validation과 check에서 모두 통과한 경우에만 쓴다.
4. 시험한 조합 수를 모두 적고, 조합이 많으면 다중 비교 보정이나 무작위 부호 검정으로 우연 가능성을 적는다.
5. {IDEAS} 의 해당 줄 끝에 "(시도: {hid}, 결과)"를 덧붙이고, 새로 떠오른 아이디어가 있으면 목록 끝에 한 줄로 더한다. 다른 파일은 실험 폴더 밖에서 고치지 않는다.
6. 답변 첫 줄은 정확히 "결과: {hid} <candidate|rejected|hold> <한 줄 요약>" 형식으로 쓴다.

{COMMON.read_text()}"""
    entry = {"id": hid, "author": ai, "chat": f"{role}/{chat}", "folder": str(folder), "started": now().isoformat(timespec="minutes"), "status": "running"}
    state["experiments"].append(entry)
    save(state)
    answer = team(role, chat, prompt, HUNT / "runs" / f"{hid}.log")
    found = re.search(rf"결과: {hid} (candidate|rejected|hold) ?(.*)", answer)
    # Antigravity tends to end its turn once the backtest runs in the background. Wait for summary.json without
    # spending tokens, then ask once for the report it owes.
    waited = 0
    while not found and not any((f / "summary.json").exists() for f in RESEARCH.glob(f"*-{hid}-*")) and waited < WAIT_MINUTES:
        time.sleep(300)
        waited += 5
    if not found:
        answer = team(role, chat, f"""실험 {hid}의 실행이 끝났는지 확인한다. 끝나지 않았으면 끝날 때까지 기다린다. 그다음 report.md와 summary.json을 마무리하고 {IDEAS} 의 해당 줄을 갱신한 뒤, 답변 첫 줄을 정확히 "결과: {hid} <candidate|rejected|hold> <한 줄 요약>"으로 쓴다.""",
                      HUNT / "runs" / f"{hid}-followup.log")
        found = re.search(rf"결과: {hid} (candidate|rejected|hold) ?(.*)", answer)
    folders = sorted(RESEARCH.glob(f"*-{hid}-*"))
    result = summary_of(folders[-1]) if folders else {}
    entry.update(status=(result.get("status") or (found.group(1) if found else "error")),
                 line=(found.group(2).strip() if found else headline(folders[-1]) if folders else ""),
                 folder=str(folders[-1]) if folders else str(folder), finished=now().isoformat(timespec="minutes"))
    if entry["status"] == "candidate":
        entry["status"] = "audit"
    save(state)
    note(f"- {hid} {entry['status']} ({ai}): {entry['line']} ({entry['folder']})")
    subprocess.run([*TEAM, "close", f"{role}/{chat}"], cwd=MAIN, capture_output=True)


def audit(state: dict, entry: dict) -> None:
    """Two independent audits of a candidate. It is alpha only when every audit that ran passes."""
    author = entry.get("author", "codex")
    role, auditor = AUDITORS[author]
    ask = f"""알파 후보 독립 감사: {entry['folder']} 의 실험 {entry['id']}({author} 작성)를 처음부터 의심하며 검토한다. hypothesis.md, report.md, summary.json, 실행 코드와 거래 원장을 읽고, 필요하면 같은 데이터로 핵심 수치를 다시 계산한다.
확인할 것: 미래 참조(그 시각에 알 수 없던 값), 사전 등록 뒤 규칙 변경, 비용과 체결 가정(개별주 매도세 0.20퍼센트, 체결 오차), 기간 분할과 파라미터 선택이 train에서만 이뤄졌는지, 시험한 조합 수 대비 우연 가능성, 이익 집중, 생존 편향과 테마 구성 사후 편향, 운영 엔진(/root/stockpilot/backend/app/backtest/engine.py)과의 차이.
실험 폴더 밖에 쓰지 않고 실험 폴더 안에도 audit-<이름>.md 한 파일만 쓴다. 답변 첫 줄은 정확히 "감사: 통과" 또는 "감사: 불통과 <이유 한 줄>"로 쓴다. 가운뎃점 문자를 쓰지 않는다."""
    verdicts = entry.setdefault("audits", {})
    if auditor not in verdicts:
        chat = f"hunt-audit-{entry['id'].lower()}"
        text = team(role, chat, ask, HUNT / "runs" / f"{entry['id']}-audit-{auditor}.log")
        verdicts[auditor] = "pass" if "감사: 통과" in text else "fail"
        subprocess.run([*TEAM, "close", f"{role}/{chat}"], cwd=MAIN, capture_output=True)
        save(state)
    if verdicts[auditor] == "pass" and "claude" not in verdicts:
        before = claude_fits(state)
        if not before:
            save(state)
            return  # waits for the budget of a later week; experiments go on meanwhile
        text = claude_audit(entry, ask)
        after = claude_week()
        if after and after[0] == before[0]:
            state["claude"]["spent"] = round(state["claude"]["spent"] + max(0.0, after[1] - before[1]), 2)
        verdicts["claude"] = "pass" if "감사: 통과" in text else "fail"
    passed = all(v == "pass" for v in verdicts.values())
    entry["status"] = "alpha" if passed else "rejected-audit"
    if passed:
        state["found"].append(entry["id"])
    save(state)
    note(f"- {entry['id']} 감사 {verdicts} -> {entry['status']}")


def claude_fits(state: dict) -> tuple[str, float] | None:
    """The usage before a Claude step when one more audit stays within the hunt's share of the week, else None."""
    before = claude_week()
    if not before:
        return None
    budget = state["claude"]
    if budget["week"] != before[0]:
        budget.update(week=before[0], spent=0.0)
    return before if budget["spent"] + CLAUDE_AUDIT_COST <= CLAUDE_SHARE else None


def claude_audit(entry: dict, ask: str) -> str:
    """A Claude worker reads the experiment folder in a fresh, short session."""
    log = HUNT / "runs" / f"{entry['id']}-audit-claude.log"
    result = subprocess.run(["claude", "-p", ask, "--permission-mode", "auto", "--output-format", "text"], cwd=entry["folder"],
                            capture_output=True, text=True, timeout=3 * 3600, stdin=subprocess.DEVNULL)
    log.write_text(result.stdout + result.stderr)
    return result.stdout


def write_doc(state: dict) -> None:
    rows = ["| 실험 | 상태 | 요약 | 폴더 |", "| --- | --- | --- | --- |"]
    names = {"alpha": "알파", "audit": "감사 중", "rejected-audit": "감사 불통과", "rejected": "기각", "hold": "보류", "running": "진행 중", "error": "오류"}
    for e in state["experiments"]:
        rows.append(f"| {e['id']} | {names.get(e['status'], e['status'])} | {e.get('line', '').replace('|', '/')} | `{e['folder']}` |")
    claude = state["claude"]
    DOC.write_text("\n".join([
        "# 알파 자동 탐색", "",
        f"알파 {GOAL}개를 찾을 때까지 실험을 하나씩 이어 가는 자동 탐색의 기록이다. `scripts/ai/alpha_hunt.py`가 쓰고, 손으로 고치지 않는다.", "",
        "## 지금 상태", "",
        f"- 찾은 알파: {len(state['found'])}개 {', '.join(state['found']) or ''}",
        f"- 실험 수: {len(state['experiments'])}",
        f"- 이번 주 Claude 사용(탐색분): {claude['spent']}퍼센트포인트, 상한 {CLAUDE_SHARE}",
        f"- Codex 주간 사용: {codex_used()}퍼센트, {CODEX_STOP}퍼센트에서 Codex 실험을 멈춘다",
        f"- Antigravity 사용(지금 한도 구간): {agy_used()}퍼센트, {AGY_STOP}퍼센트에서 Antigravity 실험을 멈춘다",
        f"- 마지막 갱신: {now():%Y-%m-%d %H:%M}",
        "- 알파의 조건: 실험이 validation과 check에서 공통 기각 기준을 모두 통과하고, 다른 AI(Codex 실험은 Antigravity, Antigravity 실험은 Codex)의 감사와 Claude 감사를 통과한다. 검증용 종목 시험과 운영 이식은 사용자가 정한다.", "",
        "## 실험", "", *rows, ""]))


def step() -> str:
    HUNT.joinpath("runs").mkdir(parents=True, exist_ok=True)
    state = load()
    if state.get("stopped") or len(state["found"]) >= GOAL:
        state["stopped"] = True
        save(state)
        write_doc(state)
        subprocess.run(["systemctl", "disable", "--now", "stockpilot-alpha-hunt.timer"], capture_output=True)
        return "done"
    if quiet_now(now()):
        return "quiet hours"
    reconcile(state)
    save(state)
    used = room()
    pending = next((e for e in state["experiments"] if e["status"] == "audit"
                    and (AUDITORS[e.get("author", "codex")][1] not in e.get("audits", {}) or claude_fits(state))), None)
    if pending and (AUDITORS[pending.get("author", "codex")][1] in pending.get("audits", {})
                    or has_room(AUDITORS[pending.get("author", "codex")][1], used[AUDITORS[pending.get("author", "codex")][1]])):
        audit(state, pending)
    else:
        free = [ai for ai in RUNNERS if has_room(ai, used[ai])]
        if not free:
            write_doc(state)
            return f"no room: {used}"
        # Take turns: the one that did not run the last experiment goes next, when it has room.
        last = state["experiments"][-1].get("author", "codex") if state["experiments"] else "antigravity"
        ai = next((a for a in free if a != last), free[0])
        experiment(state, ai)
    write_doc(state)
    return "stepped"


def main() -> None:
    if sys.argv[1:] == ["status"]:
        state = load()
        print(json.dumps({k: state[k] for k in ("found", "claude", "stopped")}, ensure_ascii=False), room())
        for e in state["experiments"]:
            print(e["id"], e["status"], e.get("line", ""))
        return
    HUNT.mkdir(parents=True, exist_ok=True)
    with (HUNT / ".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("already running")
            return
        print(step())


if __name__ == "__main__":
    main()
