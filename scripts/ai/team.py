#!/usr/bin/env python3
"""Runs the StockPilot AI team: one long-lived session per role, kept inside its context window.

The user talks only to the integrator (the Claude Code session in the main checkout). The integrator hands tasks to
roles with this tool and reads the answers. Roles and their AI are in roles.json next to this file.

    python3 scripts/ai/team.py run <role> "<task>" [--branch feat/x] [--base main]
    python3 scripts/ai/team.py status            # every role: AI, session, turns, context use, last task
    python3 scripts/ai/team.py board [-n 20]     # the newest lines of the work board
    python3 scripts/ai/team.py notes <role>      # the role's last handoff note
    python3 scripts/ai/team.py reset <role>      # start the role's next task in a new session

Sessions. A role keeps one session (Claude session id, Codex thread id, or Antigravity conversation id) and each task
continues it, so the role remembers the code it has read. Every answer ends with a handoff note, saved per role. When
the context of the last turn passes rotate_ratio of the AI's window, the next task opens a new session that starts
from the role brief and that note. The integrator recovers its own place from the board after its context is summarized.

State lives outside git in /root/stockpilot-wt/.ai-sessions: <role>.json, <role>.notes.md, board.md, runs/.
"""
import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
MAIN = Path(subprocess.run(["git", "-C", str(HERE), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, check=True).stdout.strip()).parent
TREES = Path(os.environ.get("STOCKPILOT_WORKTREES", MAIN.parent / "stockpilot-wt"))
STATE = TREES / ".ai-sessions"
RUNS = STATE / "runs"
CONFIG = json.loads((HERE / "roles.json").read_text(encoding="utf-8"))
ROLES = {r["id"]: r for r in CONFIG["roles"]}
KST = ZoneInfo("Asia/Seoul")
AGY = Path.home() / ".gemini" / "antigravity"
HANDOFF = "## 인계 메모"

RULES = f"""StockPilot 작업 규칙이다. 모든 작업에서 지킨다.
1. {MAIN}/AGENTS.md와 {MAIN}/스킬 정의서.md를 따른다. 이번 작업에 맞는 스킬의 SKILL.md를 읽는다. 스킬 목록에 보이지 않는 스킬은 {MAIN}/.agents/skills/<이름>/SKILL.md를 직접 읽는다.
2. 작성하거나 고치는 모든 글에 가운뎃점(U+00B7)을 쓰지 않는다.
3. git commit, git push, 배포(scripts/deploy-web.sh), 실제 DB 쓰기, 전역 설치를 하지 않는다. 합치는 일은 통합 담당(Claude Code)이 한다.
4. 증권사 키, 토큰, 비밀번호와 /srv/stockpilot-infra/api.env의 값을 출력하거나 파일에 쓰지 않는다.
5. 내 역할의 담당 경로 밖은 고치지 않는다. 밖의 변경이 필요하면 보고에 적어 통합 담당에게 넘긴다.
6. 답변은 한국어로, 아래 순서로 쓴다: 결과 요약, 읽은 스킬과 그것으로 정한 것, 바꾼 파일, 실행한 검증과 결과, 남은 일과 확인하지 못한 것.
7. 답변의 맨 끝에 "{HANDOFF}" 절을 둔다. 다음 작업이나 새 세션의 내가 이어받을 수 있게 15줄 이내로 적는다: 진행 중인 일, 알게 된 코드와 사실, 다음에 할 일, 주의할 점."""


def now() -> datetime:
    return datetime.now(KST)


def state_path(role: str) -> Path:
    return STATE / f"{role}.json"


def load_state(role: str) -> dict:
    try:
        return json.loads(state_path(role).read_text())
    except (OSError, ValueError):
        return {}


def save_state(role: str, data: dict) -> None:
    tmp = state_path(role).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(state_path(role))


def board(line: str) -> None:
    with open(STATE / "board.md", "a", encoding="utf-8") as f:
        f.write(f"- {now():%Y-%m-%d %H:%M} {line}\n")


def brief(role: dict) -> str:
    """What a new session of the role is told once, before its first task."""
    owns = ", ".join(role["owns"]) or "없음(파일을 고치지 않는다)"
    access = "담당 경로 안에서 파일을 고친다." if role["write"] else "읽기만 한다. 파일을 고치거나 명령으로 상태를 바꾸지 않는다."
    reviewer = ROLES.get(role["reviewer"], {}).get("name", "없음")
    return (f"너는 StockPilot 개발팀의 {role['no']}번 역할 \"{role['name']}\"이다. 사용자는 통합 담당(Claude Code)에게만 지시하고, "
            f"통합 담당이 너에게 작업을 넘긴다.\n하는 일: {role['duty']}\n담당 경로: {owns}\n권한: {access}\n"
            f"먼저 읽을 스킬: {', '.join(role['skills'])}\n네 결과를 검토하는 역할: {reviewer}\n\n{RULES}")


def first_prompt(role: dict, task: str, where: str, notes: str) -> str:
    carry = f"\n\n지난 세션의 인계 메모다. 이어서 일한다.\n{notes}" if notes else ""
    return f"{brief(role)}{carry}\n\n[작업] 작업 폴더: {where}\n{task}"


def next_prompt(task: str, where: str) -> str:
    return f"[새 작업] 작업 폴더: {where}\n규칙과 역할은 이 대화의 처음과 같다. 답변 끝의 \"{HANDOFF}\"도 잊지 않는다.\n{task}"


def worktree(branch: str, base: str) -> Path:
    tree = TREES / branch.split("/", 1)[-1]
    if not tree.exists():
        subprocess.run(["bash", str(MAIN / "scripts" / "worktree.sh"), "new", branch, base], check=True, stdout=sys.stderr)
    return tree


# Each runner returns (session id, answer text, context tokens of the last turn).

def run_claude(prompt: str, cwd: Path, session: str | None, log: Path) -> tuple[str, str, int]:
    cmd = ["claude", "-p", "--output-format", "json", "--permission-mode", "auto"]
    if session:
        cmd += ["--resume", session]
    with open(log, "w") as err:
        done = subprocess.run(cmd + [prompt], cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, text=True)
    try:
        data = json.loads(done.stdout)
    except ValueError:
        raise SystemExit(f"Claude gave no JSON (exit {done.returncode}). See {log}")
    if data.get("is_error"):
        raise SystemExit(f"Claude failed: {str(data.get('result'))[:300]}. See {log}")
    last = (data.get("usage", {}).get("iterations") or [data.get("usage", {})])[-1]
    context = sum(last.get(k, 0) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
    return data["session_id"], data.get("result", ""), context


def run_codex(prompt: str, cwd: Path, session: str | None, write: bool, log: Path, out: Path) -> tuple[str, str, int]:
    sandbox = "workspace-write" if write else "read-only"
    config = ["-c", f'sandbox_mode="{sandbox}"']
    if write:
        # The backend tests reach PostgreSQL on localhost, which the write sandbox blocks without network access.
        config += ["-c", "sandbox_workspace_write.network_access=true"]
    common = ["--json", "--trust", "--skip-git-repo-check", "-o", str(out)] + config
    cmd = ["codex", "exec", "resume"] + common + [session] if session else ["codex", "exec", "-C", str(cwd)] + common
    env = dict(os.environ, NUMBA_CACHE_DIR="/tmp/stockpilot-numba-cache")
    with open(log, "w") as raw:
        done = subprocess.run(cmd + [prompt], cwd=cwd, stdin=subprocess.DEVNULL, stdout=raw, stderr=subprocess.STDOUT, text=True, env=env)
    thread = session
    for line in log.read_text(errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "thread.started":
            thread = event.get("thread_id", thread)
    if done.returncode != 0 or not out.exists():
        raise SystemExit(f"Codex failed (exit {done.returncode}). See {log}")
    return thread, out.read_text(), codex_context(thread)


def codex_context(thread: str) -> int:
    """The size of the last model call, from the session log. turn.completed in --json sums every call of the turn,
    which overstates the context. The log also gives the window and the share of the Codex rate limit used."""
    logs = sorted((Path.home() / ".codex" / "sessions").glob(f"**/rollout-*-{thread}.jsonl"))
    info = {}
    for line in (logs[-1].read_text(errors="replace").splitlines() if logs else []):
        if '"token_count"' in line:
            try:
                payload = json.loads(line).get("payload", {})
            except ValueError:
                continue
            if payload.get("info"):
                info = {"last": payload["info"].get("last_token_usage", {}), "window": payload["info"].get("model_context_window"),
                        "limit": (payload.get("rate_limits") or {}).get("primary", {}).get("used_percent")}
    if info.get("window"):
        CONFIG["ai"]["codex"]["window_tokens"] = int(info["window"])
    if info.get("limit") is not None:
        (STATE / "codex-limit.json").write_text(json.dumps({"used_percent": info["limit"], "at": now().isoformat(timespec="seconds")}))
    return int(info.get("last", {}).get("total_tokens") or 0)


def agy_env() -> dict:
    daemons = sorted((p for p in (AGY / "daemon").glob("ls_*.json")), key=lambda p: p.stat().st_mtime, reverse=True)
    if not daemons:
        raise SystemExit("Antigravity is not running on this server.")
    daemon = json.loads(daemons[0].read_text())
    project = ""
    for path in (Path.home() / ".gemini" / "config" / "projects").glob("*.json"):
        data = json.loads(path.read_text())
        for res in data.get("projectResources", {}).get("resources", []):
            if res.get("gitFolder", {}).get("folderUri") == f"file://{MAIN}":
                project = data["id"]
    if not project:
        raise SystemExit(f"No Antigravity project for {MAIN}. Open the folder once in the Antigravity app.")
    return dict(os.environ, ANTIGRAVITY_LS_ADDRESS=f"127.0.0.1:{daemon['httpPort']}", ANTIGRAVITY_CSRF_TOKEN=daemon["csrfToken"],
                ANTIGRAVITY_PROJECT_ID=project)


def run_antigravity(prompt: str, title: str, session: str | None, log: Path) -> tuple[str, str, int]:
    env, api = agy_env(), str(AGY / "bin" / "agentapi")
    model = CONFIG["ai"]["antigravity"].get("model", "flash")
    if session:
        transcript = AGY / "brain" / session / ".system_generated" / "logs" / "transcript_full.jsonl"
        before = len(transcript.read_text().splitlines()) if transcript.exists() else 0
        done = subprocess.run([api, "send-message", session, prompt], env=env, capture_output=True, text=True)
    else:
        before = 0
        done = subprocess.run([api, "new-conversation", f"--model={model}", f"--title={title}", prompt], env=env, capture_output=True, text=True)
    log.write_text(done.stdout + done.stderr)
    if done.returncode != 0 or '"error"' in done.stdout:
        raise SystemExit(f"Antigravity refused the message. See {log}")
    if not session:
        session = json.loads(done.stdout)["response"]["newConversation"]["conversationId"]
    transcript = AGY / "brain" / session / ".system_generated" / "logs" / "transcript_full.jsonl"
    deadline, quiet, count = time.time() + int(os.environ.get("AGY_TIMEOUT", "900")), 0, -1
    while time.time() < deadline:
        time.sleep(5)
        if not transcript.exists():
            continue
        rows = [json.loads(line) for line in transcript.read_text().splitlines() if line.strip()]
        last = rows[-1] if rows else {}
        finished = len(rows) > before + 1 and last.get("type") == "PLANNER_RESPONSE" and last.get("content") and not last.get("tool_calls")
        quiet = quiet + 1 if finished and len(rows) == count else 0
        count = len(rows)
        if quiet >= 2:
            return session, last["content"], int(last.get("input_tokens") or 0) + int(last.get("cache_read_tokens") or 0)
    raise SystemExit(f"Antigravity gave no final answer in time. It may wait for approval in the app (conversation {session}).")


def run(args) -> None:
    role = ROLES.get(args.role) or sys.exit(f"Unknown role {args.role}. Roles: {', '.join(ROLES)}")
    if role["ai"] == "self":
        sys.exit(f"{role['name']} is the Claude Code session that talks to the user. It does this work itself.")
    if role["write"] and role["ai"] != "antigravity" and not args.branch and not role["owns"][0].startswith("/"):
        sys.exit(f"{role['name']} writes files: give it --branch so it works in its own worktree, never on main.")
    outside = role["owns"] and role["owns"][0].startswith("/")
    if args.branch:
        cwd = worktree(args.branch, args.base)
        where = f"{cwd} (브랜치 {args.branch})"
    elif outside:
        cwd = Path(role["owns"][0])
        where = f"{cwd} (저장소 밖의 담당 폴더)"
    else:
        cwd = MAIN
        where = f"{cwd} (main, 읽기 전용으로 다룬다)"
    STATE.mkdir(parents=True, exist_ok=True)
    RUNS.mkdir(exist_ok=True)
    lock = open(STATE / f"{role['id']}.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f"{role['name']} is already working on a task. Wait for it, or check: team.py status")

    state = load_state(role["id"])
    window = state.get("window_tokens") or CONFIG["ai"][role["ai"]]["window_tokens"]
    limit = int(window * CONFIG["ai"][role["ai"]]["rotate_ratio"])
    notes_file = STATE / f"{role['id']}.notes.md"
    notes = notes_file.read_text() if notes_file.exists() else ""
    session = state.get("session")
    if session and state.get("ai") != role["ai"]:
        session = None
    # Claude keeps sessions per working folder, so another worktree means a new session that starts from the note.
    if session and role["ai"] == "claude" and state.get("cwd") != str(cwd):
        board(f"{role['name']}: 작업 폴더가 바뀌어 새 Claude 세션을 연다. 인계 메모로 시작한다.")
        session = None
    if session and state.get("context_tokens", 0) >= limit:
        board(f"{role['name']}: 맥락 {state['context_tokens']:,} 토큰이 한도 {limit:,}를 넘어 새 세션으로 교체한다. 인계 메모로 시작한다.")
        session = None
    prompt = next_prompt(args.task, where) if session else first_prompt(role, args.task, where, notes)

    stamp = now().strftime("%Y%m%d-%H%M%S")
    out, log = RUNS / f"{stamp}-{role['id']}.md", RUNS / f"{stamp}-{role['id']}.log"
    title = f"{role['no']}. {role['name']}"
    print(f"{title} ({role['ai']}) {'continues session ' + session[:8] if session else 'starts a new session'} in {cwd}", file=sys.stderr)
    board(f"{title} ({role['ai']}) 시작: {args.task.splitlines()[0][:100]}" + (f" [브랜치 {args.branch}]" if args.branch else ""))
    started = time.time()
    try:
        if role["ai"] == "claude":
            session, answer, context = run_claude(prompt, cwd, session, log)
        elif role["ai"] == "codex":
            session, answer, context = run_codex(prompt, cwd, session, role["write"], log, out)
        else:
            session, answer, context = run_antigravity(prompt, title, session, log)
    except SystemExit as failure:
        board(f"{title} 실패: {failure}")
        raise
    window = CONFIG["ai"][role["ai"]]["window_tokens"]  # Codex reports its real window during the run.
    out.write_text(answer.rstrip() + "\n", encoding="utf-8")
    match = re.search(rf"^{re.escape(HANDOFF)}.*", answer, re.S | re.M)
    if match:
        notes_file.write_text(match.group(0).strip() + "\n", encoding="utf-8")
    fresh = session != state.get("session")
    save_state(role["id"], {
        "role": role["id"], "ai": role["ai"], "session": session, "branch": args.branch or "", "cwd": str(cwd),
        "started_at": now().isoformat(timespec="seconds") if fresh else state.get("started_at"),
        "turns": 1 if fresh else state.get("turns", 0) + 1, "context_tokens": context, "window_tokens": window,
        "last_task": args.task.splitlines()[0][:120], "last_answer": str(out), "updated_at": now().isoformat(timespec="seconds"),
    })
    use = f"{context:,}/{window:,} 토큰({context / window:.0%})" if context else "토큰 미확인"
    board(f"{title} 끝: {int(time.time() - started)}초, 맥락 {use}, 답변 {out}" + ("" if match else " (인계 메모 없음)"))
    print(f"\n===== {title} answer ({out}) =====\n{answer.rstrip()}\n\n[session {session}, context {use}]")


def status(_args) -> None:
    print(f"{'역할':<22} {'AI':<12} {'세션':<10} {'작업 수':>6} {'맥락 사용':>16}  마지막 작업")
    for role in CONFIG["roles"]:
        s = load_state(role["id"])
        name = f"{role['no']}. {role['name']}"
        if role["ai"] == "self":
            print(f"{name:<22} {'claude(나)':<12} {'-':<10} {'-':>6} {'-':>16}  사용자와 대화하는 세션")
            continue
        window = s.get("window_tokens") or CONFIG["ai"][role["ai"]]["window_tokens"]
        used = f"{s.get('context_tokens', 0):,} ({s.get('context_tokens', 0) / window:.0%})" if s.get("context_tokens") else "-"
        print(f"{name:<22} {role['ai']:<12} {(s.get('session') or '-')[:8]:<10} {s.get('turns', 0):>6} {used:>16}  {s.get('last_task', '')[:60]}")
    try:
        limit = json.loads((STATE / "codex-limit.json").read_text())
        print(f"\nCodex 사용 한도 소진: {limit['used_percent']}% ({limit['at']} 기준)")
    except (OSError, ValueError, KeyError):
        pass


def show_board(args) -> None:
    path = STATE / "board.md"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    print("\n".join(lines[-args.n:]) or "(작업 기록 없음)")


def notes(args) -> None:
    path = STATE / f"{args.role}.notes.md"
    print(path.read_text(encoding="utf-8") if path.exists() else "(인계 메모 없음)")


def reset(args) -> None:
    ROLES.get(args.role) or sys.exit(f"Unknown role {args.role}")
    state = load_state(args.role)
    if state:
        state["session"], state["context_tokens"] = None, 0
        save_state(args.role, state)
    board(f"{ROLES[args.role]['name']}: 사용자 요청으로 다음 작업부터 새 세션을 연다.")
    print(f"{args.role}: the next task starts a new session with the last handoff note.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run")
    p.add_argument("role")
    p.add_argument("task")
    p.add_argument("--branch")
    p.add_argument("--base", default="main")
    p.set_defaults(func=run)
    sub.add_parser("status").set_defaults(func=status)
    p = sub.add_parser("board")
    p.add_argument("-n", type=int, default=20)
    p.set_defaults(func=show_board)
    for name, func in (("notes", notes), ("reset", reset)):
        p = sub.add_parser(name)
        p.add_argument("role")
        p.set_defaults(func=func)
    args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True)
    args.func(args)


if __name__ == "__main__":
    main()
