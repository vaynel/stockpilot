#!/usr/bin/env bash
# Hands one read-only task to Antigravity on this server and saves its answer. Claude Code runs this.
#
#   bash scripts/ai/antigravity.sh "<task>"                 # flash model, waits up to 10 minutes
#   bash scripts/ai/antigravity.sh --model pro "<task>"     # flash_lite, flash, pro or a model id
#   AGY_TIMEOUT=1800 bash scripts/ai/antigravity.sh "<task>"
#
# The conversation is bound to the Antigravity project whose folder is the main checkout, so Antigravity loads AGENTS.md
# and .agents/skills. It also shows up in the Antigravity app under its title. Antigravity only reads here: its edits
# and commands wait for approval in the app, so the prompt tells it to answer in text and leave the files to Claude.
# The answer goes to /root/stockpilot-wt/.ai-runs/<time>-antigravity-<title>.md and is printed at the end.
set -euo pipefail

main_root="$(cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --path-format=absolute --git-common-dir)/.." && pwd)"
tree_root="${STOCKPILOT_WORKTREES:-$(dirname "$main_root")/stockpilot-wt}"
runs="$tree_root/.ai-runs"
agy_home="$HOME/.gemini/antigravity"
model=flash
if [[ "${1:-}" == "--model" ]]; then model="${2:?model}"; shift 2; fi
task="${1:-}"
[[ -n "$task" ]] || { sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 2; }
mkdir -p "$runs"

# The running language server writes its port and CSRF token here. The token is never printed.
daemon="$(ls -t "$agy_home"/daemon/ls_*.json 2>/dev/null | grep -v '\.json\.' | head -1 || true)"
[[ -n "$daemon" ]] || { echo "Antigravity is not running on this server (no $agy_home/daemon/ls_*.json)." >&2; exit 1; }
read -r port token < <(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["httpPort"], d["csrfToken"])' "$daemon")
project="$(python3 - "$main_root" <<'EOF'
import glob, json, os, sys
want = "file://" + sys.argv[1]
for path in glob.glob(os.path.expanduser("~/.gemini/config/projects/*.json")):
    data = json.load(open(path))
    for res in data.get("projectResources", {}).get("resources", []):
        if res.get("gitFolder", {}).get("folderUri") == want:
            print(data["id"]); sys.exit()
EOF
)"
[[ -n "$project" ]] || { echo "No Antigravity project for $main_root. Open the folder once in the Antigravity app." >&2; exit 1; }
export ANTIGRAVITY_LS_ADDRESS="127.0.0.1:$port" ANTIGRAVITY_CSRF_TOKEN="$token" ANTIGRAVITY_PROJECT_ID="$project"

title="Claude 요청 $(date +%m%d-%H%M)"
prompt="Claude Code가 보낸 작업이다. 사용자는 Claude를 통해서만 지시한다.
규칙: AGENTS.md와 스킬 정의서.md를 따르고 맞는 스킬을 읽는다. 스킬 목록에 보이지 않는 스킬(technical-writing, unslop 등)은 .agents/skills/<이름>/SKILL.md 파일을 직접 읽는다. 파일을 고치거나 명령을 실행하지 않는다. 결과는 답변 글로만 낸다.
가운뎃점(U+00B7)을 쓰지 않는다. 답변은 한국어로, 근거가 된 파일과 줄을 함께 적는다.

$task"
answer="$("$agy_home/bin/agentapi" new-conversation --model="$model" --title="$title" "$prompt")"
id="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["response"]["newConversation"]["conversationId"])' <<<"$answer")" \
    || { echo "Antigravity refused the conversation: $answer" >&2; exit 1; }
transcript="$agy_home/brain/$id/.system_generated/logs/transcript_full.jsonl"
out="$runs/$(date +%Y%m%d-%H%M%S)-antigravity-$id.md"
echo "Antigravity conversation $id (\"$title\"), model $model. Waiting..." >&2

# Done when the newest step is a model answer with text and no pending tool call, and nothing new arrives for 10 seconds.
deadline=$(( $(date +%s) + ${AGY_TIMEOUT:-600} ))
last_count=-1 still=0
while (( $(date +%s) < deadline )); do
    sleep 5
    [[ -f "$transcript" ]] || continue
    state="$(python3 - "$transcript" <<'EOF'
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
last = rows[-1] if rows else {}
done = last.get("type") == "PLANNER_RESPONSE" and last.get("content") and not last.get("tool_calls")
print(len(rows), "done" if done else "busy")
EOF
)"
    count="${state% *}"
    if [[ "${state#* }" == done && "$count" == "$last_count" ]]; then still=$((still + 1)); else still=0; fi
    last_count="$count"
    if (( still >= 2 )); then
        python3 - "$transcript" "$out" <<'EOF'
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1]) if line.strip()]
open(sys.argv[2], "w").write(rows[-1]["content"].rstrip() + "\n")
EOF
        printf '\n===== Antigravity answer (%s) =====\n' "$out"
        cat "$out"
        exit 0
    fi
done
echo "No final answer after ${AGY_TIMEOUT:-600} seconds. It may be waiting for approval in the Antigravity app: conversation \"$title\"." >&2
exit 1
