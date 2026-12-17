#!/usr/bin/env bash
# Creates and removes one worktree per AI session, next to the main StockPilot checkout.
#
#   bash scripts/worktree.sh new feat/api-weekly-report [base]   # ../stockpilot-wt/api-weekly-report on a new branch
#   bash scripts/worktree.sh list
#   bash scripts/worktree.sh remove feat/api-weekly-report [--delete-branch]
#   bash scripts/worktree.sh prune
#
# A new worktree gets a symbolic link to the main checkout's .claude/skills, which git does not track.
# Remove refuses a worktree with uncommitted changes, and --delete-branch deletes only a merged branch.
set -euo pipefail

main_root="$(cd "$(git rev-parse --git-common-dir)/.." && pwd)"
tree_root="${STOCKPILOT_WORKTREES:-$(dirname "$main_root")/stockpilot-wt}"

usage() {
    sed -n '2,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 2
}

# feat/api-weekly-report -> api-weekly-report
dir_of() {
    printf '%s/%s\n' "$tree_root" "${1#*/}"
}

link_skills() {
    local tree="$1" skills="$main_root/.claude/skills"
    if [[ ! -d "$skills" ]]; then
        printf 'No skills in %s. Run bash scripts/install-claude-skills.sh in the main checkout first.\n' "$skills" >&2
        return
    fi
    mkdir -p "$tree/.claude"
    if [[ -e "$tree/.claude/skills" && ! -L "$tree/.claude/skills" ]]; then
        printf 'Kept the existing %s/.claude/skills.\n' "$tree"
        return
    fi
    ln -sfn "$skills" "$tree/.claude/skills"
    printf 'Linked %s/.claude/skills -> %s\n' "$tree" "$skills"
}

new() {
    local branch="${1:-}" base="${2:-main}" tree
    [[ -n "$branch" ]] || usage
    tree="$(dir_of "$branch")"
    if [[ -e "$tree" ]]; then
        printf '%s already exists.\n' "$tree" >&2
        exit 1
    fi
    mkdir -p "$tree_root"
    if git -C "$main_root" show-ref --verify --quiet "refs/heads/$branch"; then
        git -C "$main_root" worktree add "$tree" "$branch"
    else
        git -C "$main_root" worktree add -b "$branch" "$tree" "$base"
    fi
    link_skills "$tree"
    cat <<EOF

Worktree ready: $tree (branch $branch)
Next steps in the worktree:
  backend:  cd $tree/backend && ln -s $main_root/backend/.venv .venv && ./run.sh pytest -q
  frontend: cd $tree/frontend && npm ci
Run database migrations and bash scripts/deploy-web.sh only from $main_root after the merge.
EOF
}

remove() {
    local target="${1:-}" delete_branch="${2:-}" tree branch
    [[ -n "$target" ]] || usage
    if [[ -d "$target" ]]; then tree="$(cd "$target" && pwd)"; else tree="$(dir_of "$target")"; fi
    [[ -d "$tree" ]] || { printf 'No worktree at %s.\n' "$tree" >&2; exit 1; }
    [[ "$tree" != "$main_root" ]] || { printf 'Refusing to remove the main checkout.\n' >&2; exit 1; }
    branch="$(git -C "$tree" branch --show-current)"
    # The links are not tracked, so git would count them as untracked files and refuse.
    [[ -L "$tree/.claude/skills" ]] && rm "$tree/.claude/skills"
    [[ -L "$tree/backend/.venv" ]] && rm "$tree/backend/.venv"
    if [[ -n "$(git -C "$tree" status --porcelain)" ]]; then
        link_skills "$tree" >/dev/null
        printf 'Uncommitted changes in %s. Commit or discard them first:\n' "$tree" >&2
        git -C "$tree" status --short >&2
        exit 1
    fi
    git -C "$main_root" worktree remove "$tree"
    printf 'Removed %s\n' "$tree"
    if [[ "$delete_branch" == "--delete-branch" && -n "$branch" ]]; then
        git -C "$main_root" branch -d "$branch"
    fi
}

case "${1:-}" in
    new) shift; new "$@" ;;
    list) git -C "$main_root" worktree list ;;
    remove) shift; remove "$@" ;;
    prune) git -C "$main_root" worktree prune -v ;;
    *) usage ;;
esac
