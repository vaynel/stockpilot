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
vercel_revision=ba46938889d4e58635362fb8f618e1178ac3ec46
install_skill web-design-guidelines vercel-labs/agent-skills "$vercel_revision" skills/web-design-guidelines
install_skill react-best-practices vercel-labs/agent-skills "$vercel_revision" skills/react-best-practices
install_skill composition-patterns vercel-labs/agent-skills 5a37a6329fbad3666c3207392a6a7c0110e92efb skills/composition-patterns

toolkit_revision=3027f20f3181758385a1bb8c022d4041dfb4de84
install_skill design-system-starter softaworks/agent-toolkit "$toolkit_revision" skills/design-system-starter
install_skill commit-work softaworks/agent-toolkit "$toolkit_revision" skills/commit-work

pstack_revision=eb4db2b55b2b7dec3d9282754cddf0a56bf4ff10
install_skill unslop cursor/plugins "$pstack_revision" pstack/skills/unslop
# Claude also gets technical-writing from the pstack plugin. The copy here is for Codex and Antigravity.
install_skill technical-writing cursor/plugins "$pstack_revision" pstack/skills/technical-writing

superpowers_revision=22f0b463e7a5e579904dd6211a520321035526f7
install_skill finishing-a-development-branch obra/superpowers "$superpowers_revision" skills/finishing-a-development-branch
install_skill verification-before-completion obra/superpowers "$superpowers_revision" skills/verification-before-completion
install_skill using-git-worktrees obra/superpowers "$superpowers_revision" skills/using-git-worktrees
install_skill writing-plans obra/superpowers "$superpowers_revision" skills/writing-plans
install_skill subagent-driven-development obra/superpowers "$superpowers_revision" skills/subagent-driven-development

# Architecture and flow diagrams as one HTML file with inline SVG.
install_skill diagram-design cathrynlavery/diagram-design ff5f21a83c6d9376c111024d0fa8f375c01627fd skills/diagram-design
install_skill wireframe paperclipai/paperclip dadbc495b3cbdc171fddc40d09aafcc3e9206305 packages/skills-catalog/catalog/bundled/product/wireframe

agents_revision=c96b5f6552dba32e4492307493ee613581430715
install_skill api-design-principles wshobson/agents "$agents_revision" plugins/backend-development/skills/api-design-principles
install_skill postgresql-table-design wshobson/agents "$agents_revision" plugins/database-design/skills/postgresql-table-design
install_skill incident-runbook-templates wshobson/agents "$agents_revision" plugins/incident-response/skills/incident-runbook-templates
install_skill git-advanced-workflows wshobson/agents "$agents_revision" plugins/developer-essentials/skills/git-advanced-workflows
install_skill backtesting-frameworks wshobson/agents "$agents_revision" plugins/quantitative-trading/skills/backtesting-frameworks
install_skill risk-metrics-calculation wshobson/agents "$agents_revision" plugins/quantitative-trading/skills/risk-metrics-calculation
install_skill fastapi-templates wshobson/agents "$agents_revision" plugins/api-scaffolding/skills/fastapi-templates
install_skill async-python-patterns wshobson/agents "$agents_revision" plugins/python-development/skills/async-python-patterns
install_skill python-testing-patterns wshobson/agents "$agents_revision" plugins/python-development/skills/python-testing-patterns
install_skill python-performance-optimization wshobson/agents "$agents_revision" plugins/python-development/skills/python-performance-optimization
install_skill sql-optimization-patterns wshobson/agents "$agents_revision" plugins/developer-essentials/skills/sql-optimization-patterns
install_skill database-migration wshobson/agents "$agents_revision" plugins/framework-migration/skills/database-migration
install_skill error-handling-patterns wshobson/agents "$agents_revision" plugins/developer-essentials/skills/error-handling-patterns
install_skill auth-implementation-patterns wshobson/agents "$agents_revision" plugins/developer-essentials/skills/auth-implementation-patterns
install_skill e2e-testing-patterns wshobson/agents "$agents_revision" plugins/developer-essentials/skills/e2e-testing-patterns
install_skill github-actions-templates wshobson/agents "$agents_revision" plugins/cicd-automation/skills/github-actions-templates
install_skill wicked-garden-product-acceptance-criteria mikeparcewski/wicked-garden f96ec1981b8d96345a36e88ffac73630a05d4e3c skills/product/acceptance-criteria

# Codex and Antigravity read <repository>/.agents/skills. Point it at the same skills, so the three AIs read one set.
if [[ "$destination" == "$repo_root/.claude/skills" ]]; then
    mkdir -p "$repo_root/.agents"
    ln -sfn ../.claude/skills "$repo_root/.agents/skills"
    printf 'Linked .agents/skills -> .claude/skills\n'
fi
