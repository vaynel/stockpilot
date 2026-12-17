#!/usr/bin/env bash
# One worktree, one branch and one tmux session per AI task, next to the main StockPilot checkout.
#
#   bash scripts/worktree.sh start feat/api-weekly-report claude [base]   # worktree, then Claude Code in tmux
#   bash scripts/worktree.sh start test/report-cases codex                # the same with Codex
#   bash scripts/worktree.sh new feat/api-weekly-report [base]            # worktree only
#   bash scripts/worktree.sh list                                         # worktrees and their tmux sessions
#   bash scripts/worktree.sh attach feat/api-weekly-report                # back into its tmux session
#   bash scripts/worktree.sh remove feat/api-weekly-report [--delete-branch]
#   bash scripts/worktree.sh prune
#
# A worktree lives in ../stockpilot-wt/<last part of the branch>. It gets links to the main checkout's .claude/skills,
# .agents/skills (what Codex and Antigravity read), backend/.venv and frontend/node_modules, none of which git tracks.
# Remove stops the tmux session, refuses a worktree with uncommitted changes, and --delete-branch deletes only a merged branch.
set -euo pipefail

main_root="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
tree_root="${STOCKPILOT_WORKTREES:-$(dirname "$main_root")/stockpilot-wt}"
LINKS=(".claude/skills" ".agents/skills" "backend/.venv" "frontend/node_modules")

usage() {
    sed -n '2,15p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
}

# feat/api-weekly-report -> api-weekly-report
name_of() {
    printf '%s\n' "${1#*/}"
}

dir_of() {
    printf '%s/%s\n' "$tree_root" "$(name_of "$1")"
}

# tmux does not allow dots or colons in a session name.
session_of() {
    printf 'wt-%s\n' "$(name_of "$1" | tr '.:' '--')"
}

link_shared() {
    local tree="$1" path source
    for path in "${LINKS[@]}"; do
        source="$main_root/$path"
        if [[ ! -e "$source" ]]; then
            printf 'Skipped %s: %s is missing. Run bash scripts/install-claude-skills.sh in the main checkout.\n' "$path" "$source" >&2
            continue
        fi
        if [[ -e "$tree/$path" && ! -L "$tree/$path" ]]; then
            printf 'Kept the existing %s/%s.\n' "$tree" "$path"
            continue
        fi
        mkdir -p "$(dirname "$tree/$path")"
        ln -sfn "$(readlink -f "$source")" "$tree/$path"
    done
    printf 'Linked %s from %s\n' "${LINKS[*]}" "$main_root"
}

new() {
    local branch="${1:-}" base="${2:-main}" tree
    [[ -n "$branch" ]] || usage
    tree="$(dir_of "$branch")"
    if [[ -e "$tree" ]]; then
        printf '%s already exists.\n' "$tree" >&2
        return 1
    fi
    mkdir -p "$tree_root"
    if git -C "$main_root" show-ref --verify --quiet "refs/heads/$branch"; then
        git -C "$main_root" worktree add "$tree" "$branch"
    else
        git -C "$main_root" worktree add -b "$branch" "$tree" "$base"
    fi
    link_shared "$tree"
    cat <<EOF

Worktree ready: $tree (branch $branch)
  backend tests: cd $tree/backend && ./run.sh pytest -q
  frontend:      cd $tree/frontend && npm ci
Run database migrations and bash scripts/deploy-web.sh only from $main_root after the merge.
EOF
}

start() {
    local branch="${1:-}" ai="${2:-}" base="${3:-main}" tree session command
    [[ -n "$branch" && -n "$ai" ]] || usage
    case "$ai" in
        claude) command="claude" ;;
        codex) command="codex" ;;
        *) printf 'The AI must be claude or codex. Antigravity opens the worktree folder in its own app.\n' >&2; exit 2 ;;
    esac
    tree="$(dir_of "$branch")"
    [[ -d "$tree" ]] || new "$branch" "$base"
    session="$(session_of "$branch")"
    if tmux has-session -t "=$session" 2>/dev/null; then
        printf 'Session %s already runs. Attaching.\n' "$session"
    else
        tmux new-session -d -s "$session" -c "$tree" "$command; exec bash"
        printf 'Started %s in tmux session %s (%s)\n' "$ai" "$session" "$tree"
    fi
    attach "$branch"
}

attach() {
    local session
    session="$(session_of "${1:?branch}")"
    tmux has-session -t "=$session" 2>/dev/null || { printf 'No tmux session %s. Start one with: start <branch> claude|codex\n' "$session" >&2; exit 1; }
    if [[ -n "${TMUX:-}" ]] && tmux switch-client -t "=$session" 2>/dev/null; then
        return
    elif [[ -z "${TMUX:-}" && -t 0 && -t 1 ]]; then
        tmux attach -t "=$session"
    else
        printf 'Attach with: tmux attach -t %s   (inside tmux: Ctrl+B then S to pick it)\n' "$session"
    fi
}

list() {
    local line path branch session state
    while read -r line; do
        path="${line%% *}"
        branch="$(git -C "$path" branch --show-current 2>/dev/null || true)"
        state="-"
        if [[ -n "$branch" && "$path" == "$tree_root"/* ]]; then
            session="$(session_of "$branch")"
            tmux has-session -t "=$session" 2>/dev/null && state="tmux $session"
        fi
        printf '%-60s %-40s %s\n' "$path" "${branch:-(detached)}" "$state"
    done < <(git -C "$main_root" worktree list)
}

remove() {
    local target="${1:-}" delete_branch="${2:-}" tree branch path
    [[ -n "$target" ]] || usage
    if [[ -d "$target" ]]; then tree="$(cd "$target" && pwd)"; else tree="$(dir_of "$target")"; fi
    [[ -d "$tree" ]] || { printf 'No worktree at %s.\n' "$tree" >&2; exit 1; }
    [[ "$tree" != "$main_root" ]] || { printf 'Refusing to remove the main checkout.\n' >&2; exit 1; }
    branch="$(git -C "$tree" branch --show-current)"
    # Remove only the links, never what they point to. A branch made before a link was ignored would count it as untracked.
    for path in "${LINKS[@]}"; do
        if [[ -L "$tree/$path" ]]; then rm "$tree/$path"; fi
    done
    if [[ -n "$(git -C "$tree" status --porcelain)" ]]; then
        printf 'Uncommitted changes in %s. Commit or discard them first:\n' "$tree" >&2
        git -C "$tree" status --short >&2
        link_shared "$tree" >/dev/null
        exit 1
    fi
    if [[ -n "$branch" ]] && tmux has-session -t "=$(session_of "$branch")" 2>/dev/null; then
        tmux kill-session -t "=$(session_of "$branch")"
        printf 'Stopped tmux session %s\n' "$(session_of "$branch")"
    fi
    git -C "$main_root" worktree remove "$tree"
    printf 'Removed %s\n' "$tree"
    if [[ "$delete_branch" == "--delete-branch" && -n "$branch" ]]; then
        git -C "$main_root" branch -d "$branch"
    fi
}

case "${1:-}" in
    new) shift; new "$@" ;;
    start) shift; start "$@" ;;
    attach) shift; attach "$@" ;;
    list) list ;;
    remove) shift; remove "$@" ;;
    prune) git -C "$main_root" worktree prune -v ;;
    *) usage ;;
esac
