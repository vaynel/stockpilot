#!/usr/bin/env bash
# Install the StockPilot design skills as Claude Code skills at pinned revisions.
# Usage: bash scripts/install-claude-skills.sh [destination]
# The default destination is .claude/skills in this repository.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
destination="${1:-$repo_root/.claude/skills}"
cache="$(mktemp -d)"
trap 'rm -rf "$cache"' EXIT
mkdir -p "$destination"

# Download one repository revision once and print the extracted directory.
fetch() {
    local repo="$1" revision="$2" dir="$cache/${1//\//_}_$2"
    if [[ ! -d "$dir" ]]; then
        mkdir -p "$dir"
        curl -fsSL "https://codeload.github.com/$repo/tar.gz/$revision" | tar -xz -C "$dir" --strip-components=1
    fi
    printf '%s\n' "$dir"
}

install_skill() {
    local name="$1" repo="$2" revision="$3" path="$4" source
    if [[ -f "$destination/$name/SKILL.md" ]]; then
        printf 'Already present: %s\n' "$name"
        return
    fi
    source="$(fetch "$repo" "$revision")/$path"
    if [[ ! -f "$source/SKILL.md" ]]; then
        printf 'Missing SKILL.md: %s %s\n' "$repo" "$path" >&2
        exit 1
    fi
    cp -R "$source" "$destination/$name"
    printf 'Installed: %s\n' "$name"
}

dembrandt_revision=cd3ff4b085557fe20f2f247dd853e4be7df583f3
dembrandt_dir="$(fetch dembrandt/dembrandt-skills "$dembrandt_revision")"
for skill_dir in "$dembrandt_dir"/skills/*/; do
    skill="$(basename "$skill_dir")"
    install_skill "$skill" dembrandt/dembrandt-skills "$dembrandt_revision" "skills/$skill"
done

figma_revision=5e4790847aedd4312fff65a11f7695c9c9382be0
for skill in figma-use figma-generate-design figma-generate-library figma-spec figma-design-to-code; do
    install_skill "$skill" figma/mcp-server-guide "$figma_revision" "skills/$skill"
done
install_skill figma-designer elayadesign/ai-design-skills 456d9e0d3e2d84c748bb143c6ca3d90c45e16213 skills/figma-designer

console_revision=2c706464db6ad112fe7dfc68f47bb79dcc02cc37
for skill in accessibility-review design-code-parity grade-generation; do
    install_skill "$skill" southleft/figma-console-mcp "$console_revision" "skills/$skill"
done

install_skill ui-ux-pro-max nextlevelbuilder/ui-ux-pro-max-skill 11ca2b3bdd555649f278ee348c32a9302b24dcf1 .claude/skills/ui-ux-pro-max
install_skill impeccable pbakaus/impeccable 2fc5e1459efbbf06d92c7306517c286bf12490cf .claude/skills/impeccable
install_skill interface-design Dammyjay93/interface-design 2f9be3206855bcb2d1d0af262c8bae25cba6658d .claude/skills/interface-design
install_skill playwright-cli microsoft/playwright-cli dc5f4d5616ab5a28ded12fd7101a4d49bd59a820 skills/playwright-cli
install_skill web-design-guidelines vercel-labs/agent-skills ba46938889d4e58635362fb8f618e1178ac3ec46 skills/web-design-guidelines
install_skill design-system-starter softaworks/agent-toolkit 3027f20f3181758385a1bb8c022d4041dfb4de84 skills/design-system-starter
install_skill wireframe paperclipai/paperclip dadbc495b3cbdc171fddc40d09aafcc3e9206305 packages/skills-catalog/catalog/bundled/product/wireframe

agents_revision=c96b5f6552dba32e4492307493ee613581430715
install_skill api-design-principles wshobson/agents "$agents_revision" plugins/backend-development/skills/api-design-principles
install_skill postgresql-table-design wshobson/agents "$agents_revision" plugins/database-design/skills/postgresql-table-design
install_skill incident-runbook-templates wshobson/agents "$agents_revision" plugins/incident-response/skills/incident-runbook-templates
install_skill wicked-garden-product-acceptance-criteria mikeparcewski/wicked-garden f96ec1981b8d96345a36e88ffac73630a05d4e3c skills/product/acceptance-criteria
