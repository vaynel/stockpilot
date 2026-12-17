#!/usr/bin/env bash
# Hands one task to Codex without a terminal and saves its answer. Claude Code runs this; the user talks only to Claude.
#
#   bash scripts/ai/codex.sh ask "<question>"                      # read-only, in the main checkout
#   bash scripts/ai/codex.sh review <branch> ["<focus>"]           # read-only review of <branch> against main
#   bash scripts/ai/codex.sh implement <branch> "<task>" [base]    # writes in the worktree of <branch>, never commits
#
# The answer goes to /root/stockpilot-wt/.ai-runs/<time>-codex-<mode>-<name>.md and is printed at the end.
# Every prompt starts with the StockPilot rules, because Codex has no hook that enforces them.
set -euo pipefail

main_root="$(cd "$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --path-format=absolute --git-common-dir)/.." && pwd)"
tree_root="${STOCKPILOT_WORKTREES:-$(dirname "$main_root")/stockpilot-wt}"
runs="$tree_root/.ai-runs"
mkdir -p "$runs"

usage() {
    sed -n '2,9p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
}

RULES='StockPilot 작업 규칙이다. 먼저 지킨다.
1. AGENTS.md와 스킬 정의서.md를 읽고, 이번 작업에 맞는 스킬의 SKILL.md를 .agents/skills/<이름>/에서 읽는다. 스킬 목록에 보이지 않는 스킬(technical-writing, unslop 등)은 .agents/skills/<이름>/SKILL.md 파일을 직접 읽는다.
2. 작성하거나 고치는 모든 글에 가운뎃점(U+00B7)을 쓰지 않는다.
3. git commit, git push, 배포(scripts/deploy-web.sh), 실제 DB 쓰기, 전역 설치를 하지 않는다.
4. 증권사 키, 토큰, 비밀번호와 /srv/stockpilot-infra/api.env의 값을 출력하거나 파일에 쓰지 않는다.
5. 마지막 답변은 한국어로, 아래 순서로 쓴다: 결과 요약, 읽은 스킬과 그것으로 정한 것, 바꾼 파일, 실행한 검증과 결과, 남은 일과 확인하지 못한 것.'

worktree_of() {
    printf '%s/%s\n' "$tree_root" "${1#*/}"
}

run() {
    local mode="$1" name="$2" dir="$3" sandbox="$4" prompt="$5" out log
    out="$runs/$(date +%Y%m%d-%H%M%S)-codex-$mode-${name//\//-}.md"
    log="${out%.md}.log"
    printf 'Codex %s in %s (sandbox %s). Log: %s\n' "$mode" "$dir" "$sandbox" "$log" >&2
    local args=(exec -C "$dir" -s "$sandbox" --trust --color never -o "$out")
    # The backend tests talk to PostgreSQL on localhost, which the write sandbox blocks without network access.
    [[ "$sandbox" == "workspace-write" ]] && args+=(-c sandbox_workspace_write.network_access=true)
    # vectorbt compiles with Numba, whose default cache sits beside the installed package, outside the sandbox.
    if ! NUMBA_CACHE_DIR=/tmp/stockpilot-numba-cache codex "${args[@]}" "$RULES

$prompt" </dev/null >"$log" 2>&1; then
        printf 'Codex failed. Last lines of %s:\n' "$log" >&2
        tail -20 "$log" >&2
        exit 1
    fi
    printf '\n===== Codex answer (%s) =====\n' "$out"
    cat "$out"
}

mode="${1:-}"
case "$mode" in
    ask)
        [[ -n "${2:-}" ]] || usage
        run ask question "$main_root" read-only "작업: 아래 질문에 답한다. 파일을 고치지 않는다.

$2"
        ;;
    review)
        branch="${2:-}"; [[ -n "$branch" ]] || usage
        tree="$(worktree_of "$branch")"
        [[ -d "$tree" ]] || bash "$main_root/scripts/worktree.sh" new "$branch" >&2
        run review "$branch" "$tree" read-only "작업: 브랜치 $branch를 main과 비교해 비판적으로 리뷰한다. 파일을 고치지 않는다.
git diff main...HEAD와 커밋하지 않은 변경(git diff, git status)을 모두 본다.
버그, 미래 참조, 주문 중복과 누락, 예외 경로, 테스트 빈틈, 문서 누락을 찾는다. 문제마다 파일:줄, 심각도(높음, 중간, 낮음), 고칠 방법을 적는다.
${3:+중점: $3}"
        ;;
    implement)
        branch="${2:-}"; task="${3:-}"; [[ -n "$branch" && -n "$task" ]] || usage
        tree="$(worktree_of "$branch")"
        [[ -d "$tree" ]] || bash "$main_root/scripts/worktree.sh" new "$branch" "${4:-main}" >&2
        run implement "$branch" "$tree" workspace-write "작업: 이 워크트리(브랜치 $branch)에서 아래를 구현한다. 커밋하지 않는다.
백엔드를 바꾸면 backend에서 ./run.sh pytest -q를, 프런트엔드를 바꾸면 frontend에서 npm run build를 실행하고 결과를 적는다.

$task"
        ;;
    *) usage ;;
esac
