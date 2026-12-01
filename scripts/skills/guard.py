#!/usr/bin/env python3
"""Makes Claude Code read the skills a StockPilot task calls for.

Three commands, all driven by `rules.json` next to this file.

    guard.py prompt   UserPromptSubmit hook. Names the skills the user's words call for.
    guard.py edit     PreToolUse hook on Edit and Write. Refuses the edit until the
                      skills for that file have been read in this session.
    guard.py doc      Prints 스킬 정의서.md from the rules.
    guard.py check    Lists rule skills that are not installed.

A skill counts as read when the session's transcript holds a Skill call for it, or a
Read or Bash call that names its SKILL.md.
"""
import fnmatch
import json
import os
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
RULES = json.loads((HERE / "rules.json").read_text(encoding="utf-8"))
SKILL_FILE = re.compile(r"([A-Za-z0-9_-]+)/SKILL\.md")
HOMES = [ROOT / ".claude" / "skills", Path.home() / ".claude" / "skills", Path.home() / ".claude" / "plugins"]
BUNDLED = {"dataviz", "claude-api", "code-review", "simplify", "security-review", "run"}


def plain(name: str) -> str:
    """`pstack:technical-writing` and `pstack-technical-writing` are both `technical-writing`."""
    return name.split(":")[-1].removeprefix("pstack-")


def used_in(line: str) -> set[str]:
    """The skills one transcript line shows the assistant reading."""
    if '"tool_use"' not in line or ('"Skill"' not in line and "SKILL.md" not in line):
        return set()
    try:
        blocks = json.loads(line)["message"]["content"]
    except (ValueError, KeyError, TypeError):
        return set()
    found = set()
    for block in blocks if isinstance(blocks, list) else []:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        given = block.get("input") or {}
        if block.get("name") == "Skill":
            found.add(plain(str(given.get("skill", ""))))
        elif block.get("name") in ("Read", "Bash"):
            text = str(given.get("file_path", "")) + " " + str(given.get("command", ""))
            found.update(plain(name) for name in SKILL_FILE.findall(text))
    return found


def used(session: str, transcript: str) -> set[str]:
    """Every skill read so far. Remembers how far it scanned, so each call reads only new lines."""
    note = Path(tempfile.gettempdir()) / f"stockpilot-skills-{re.sub(r'[^A-Za-z0-9-]', '', session)}.json"
    seen, at = set(), 0
    try:
        saved = json.loads(note.read_text())
        seen, at = set(saved["skills"]), saved["at"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        with open(transcript, "rb") as f:
            if at > os.path.getsize(transcript):
                seen, at = set(), 0
            f.seek(at)
            for raw in f:
                if not raw.endswith(b"\n"):
                    break
                at += len(raw)
                seen |= used_in(raw.decode("utf-8", "replace"))
    except OSError:
        return seen
    try:
        note.write_text(json.dumps({"skills": sorted(seen), "at": at}))
    except OSError:
        pass
    return seen


def rules_for(path: str) -> list[dict]:
    try:
        rel = Path(path).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return []
    if rel.startswith((".claude/", "frontend/node_modules/", "backend/.venv/")):
        return []
    hit = []
    for rule in RULES["edit"]:
        if rel in rule.get("skip", []):
            continue
        if any(fnmatch.fnmatchcase(rel, p) and ("/" in p or "/" not in rel) for p in rule["paths"]):
            hit.append(rule)
    return hit


def where(skill: str) -> str:
    for home in HOMES:
        for found in home.glob(f"**/{skill}/SKILL.md") if home.name == "plugins" else [home / skill / "SKILL.md"]:
            if found.exists():
                return str(found)
    return ""


def how(skill: str) -> str:
    path = where(skill)
    return f"`{skill}`" + (f" (Skill 도구에 없으면 Read로 {path})" if path and "plugins" in path else "")


def edit() -> None:
    event = json.load(sys.stdin)
    path = (event.get("tool_input") or {}).get("file_path", "")
    rules = rules_for(path)
    if not rules:
        return
    seen = used(event.get("session_id", ""), event.get("transcript_path", ""))
    lacking = []
    for rule in rules:
        missing = [s for s in rule.get("all", []) if s not in seen]
        if missing:
            lacking.append(f"{rule['name']}에서 먼저 읽을 스킬: {', '.join(how(s) for s in missing)}. 정할 것: {rule['why']}.")
        if rule.get("any") and not seen & set(rule["any"]):
            lacking.append(f"{rule['name']}: 이번 작업의 동작을 다루는 전문 스킬을 하나 이상 읽는다. 고를 수 있는 것은 스킬 정의서.md의 표에 있다.")
    if not lacking:
        return
    reason = (
        f"{Path(path).name} 파일을 고치기 전에 읽어야 할 스킬이 남았다. "
        + " ".join(lacking)
        + " Skill 도구로 읽은 뒤 같은 수정을 다시 한다. 읽은 스킬과 그것으로 정한 것을 보고에 적는다."
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}, ensure_ascii=False))


def prompt() -> None:
    event = json.load(sys.stdin)
    text = event.get("prompt", "")
    seen = used(event.get("session_id", ""), event.get("transcript_path", ""))
    lines = []
    for rule in RULES["prompt"]:
        words = [w for w in rule["words"] if w in text]
        if words:
            state = ", ".join(f"{s}{' (읽음)' if s in seen else ''}" for s in rule["skills"])
            lines.append(f"- {', '.join(words[:3])}: {state}. 판단할 것: {rule['judge']}")
    if not lines:
        return
    context = (
        "[스킬 정의서] 이 지시에 맞는 스킬이다. 코드를 고치거나 답을 쓰기 전에, 해당하는 스킬 가운데 읽지 않은 것을 Skill 도구로 읽는다. "
        "지시가 작업이 아니라 질문이면 건너뛴다. 보고에는 실제로 읽은 스킬과 그것으로 정한 것만 적는다.\n" + "\n".join(lines)
    )
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}, ensure_ascii=False))


def names() -> list[str]:
    found = []
    for rule in RULES["edit"]:
        found += rule.get("all", []) + rule.get("any", [])
    for rule in RULES["prompt"]:
        found += rule["skills"]
    return sorted(set(found))


def listed() -> list[str]:
    return [name for group in RULES["catalog"] for name, _ in group["skills"]]


def check() -> int:
    """Every rule skill is installed and listed, and every skill installed for this project is listed."""
    catalog = listed()
    missing = [s for s in sorted(set(names() + catalog)) if s not in BUNDLED and not where(s)]
    unlisted = sorted(set(names()) - set(catalog))
    home = ROOT / ".claude" / "skills"
    unlisted += sorted(d.name for d in home.iterdir() if (d / "SKILL.md").exists() and d.name not in catalog) if home.exists() else []
    twice = sorted({s for s in catalog if catalog.count(s) > 1})
    print("설치되지 않은 스킬: " + (", ".join(missing) or "없음"))
    print("목록에 없는 스킬: " + (", ".join(unlisted) or "없음"))
    print("두 번 적힌 스킬: " + (", ".join(twice) or "없음"))
    return 1 if missing or unlisted or twice else 0


def catalog_section() -> list[str]:
    forced = {s for rule in RULES["edit"] for s in rule.get("all", [])}
    one_of = {s for rule in RULES["edit"] for s in rule.get("any", [])}
    hinted = {s for rule in RULES["prompt"] for s in rule["skills"]}
    total = len(listed())
    out = ["## 스킬 목록", "", f"쓸 수 있는 스킬 {total}개를 일의 종류로 나눴다. 마지막 열은 훅이 그 스킬을 어떻게 다루는지다.", ""]
    out += ["| 표시 | 뜻 |", "| --- | --- |", "| 강제 | 해당 파일을 고치기 전에 반드시 읽는다. |", "| 택일 | 화면 코드를 고치기 전에 이 표시가 붙은 스킬 가운데 하나 이상을 읽는다. |", "| 알림 | 지시에 해당 낱말이 있으면 훅이 알려 준다. |", "| 필요할 때 | 훅이 다루지 않는다. 작업에 맞으면 골라 읽는다. |", ""]
    for group in RULES["catalog"]:
        out += [f"### {group['group']}", "", f"쓰는 때: {group['when']}.", "", "| 스킬 | 다루는 것 | 훅 |", "| --- | --- | --- |"]
        for name, use in group["skills"]:
            marks = [m for m, s in (("강제", forced), ("택일", one_of), ("알림", hinted)) if name in s]
            out.append(f"| `{name}` | {use} | {', '.join(marks) or '필요할 때'} |")
        out.append("")
    return out


def doc() -> None:
    out = [(HERE / "head.md").read_text(encoding="utf-8").rstrip(), ""] + catalog_section() + ["## 파일을 고치기 전에 읽어야 하는 스킬", ""]
    out += ["아래 파일을 Edit나 Write로 고치려 하면 훅이 이 세션의 기록을 확인한다. 스킬을 읽지 않았으면 수정을 거절하고 읽을 스킬을 알려 준다.", ""]
    out += ["| 작업 | 고치는 파일 | 반드시 읽을 스킬 | 그 스킬로 정하는 것 |", "| --- | --- | --- | --- |"]
    for rule in RULES["edit"]:
        need = ", ".join(f"`{s}`" for s in rule.get("all", []))
        if rule.get("any"):
            need += " 그리고 아래 전문 스킬 가운데 하나 이상"
        skip = f" ({', '.join(rule['skip'])} 제외. 코드에서 만드는 문서다.)" if rule.get("skip") else ""
        out.append(f"| {rule['name']} | {', '.join(f'`{p}`' for p in rule['paths'])}{skip} | {need} | {rule['why']} |")
    special = next(r["any"] for r in RULES["edit"] if r.get("any"))
    out += ["", "화면 코드의 전문 스킬은 다음과 같다. 이번 작업이 바꾸는 동작에 맞는 것을 고른다.", "", ", ".join(f"`{s}`" for s in special) + ".", ""]
    out += ["## 지시의 낱말에 따라 알려 주는 스킬", ""]
    out += ["사용자의 지시에 아래 낱말이 있으면 훅이 해당 스킬과 판단할 것을 Claude에게 알려 준다. 이 표는 알림이고 수정을 막지는 않는다. 수정을 막는 것은 위의 표다.", ""]
    out += ["| 지시에 있는 낱말 | 읽을 스킬 | 그 스킬로 판단할 것 |", "| --- | --- | --- |"]
    for rule in RULES["prompt"]:
        out.append(f"| {', '.join(rule['words'])} | {', '.join(f'`{s}`' for s in rule['skills'])} | {rule['judge']} |")
    out += ["", (HERE / "tail.md").read_text(encoding="utf-8").rstrip(), ""]
    print("\n".join(out))


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "doc":
        doc()
    elif command == "check":
        sys.exit(check())
    elif command in ("edit", "prompt"):
        try:
            edit() if command == "edit" else prompt()
        except Exception as error:  # A broken guard must not stop all work.
            print(f"skill guard: {error}", file=sys.stderr)
    else:
        sys.exit(__doc__)
