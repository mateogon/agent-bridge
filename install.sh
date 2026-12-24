#!/usr/bin/env bash
# Install or update Agent Bridge for the current user. Changed files are backed up first.
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "python3 is required." >&2; exit 1; }

home="$HOME/.agent-bridge"
backup="$home/backups/$(date +%Y%m%d-%H%M%S)"

put() {  # put SOURCE TARGET MODE
  if [ -e "$2" ] && ! cmp -s "$1" "$2"; then
    mkdir -p "$backup$(dirname "${2#"$HOME"}")"
    cp -p "$2" "$backup${2#"$HOME"}"
    echo "Backed up $2"
  fi
  mkdir -p "$(dirname "$2")"
  cp "$1" "$2.new" && chmod "$3" "$2.new" && mv "$2.new" "$2"
}

for name in bridge codex-send codex-status; do put "bin/$name" "$home/bin/$name" 755; done
put PROTOCOL.md "$home/PROTOCOL.md" 644
put skills/claude/SKILL.md "$HOME/.claude/skills/agent-bridge/SKILL.md" 644
put skills/codex/SKILL.md "$HOME/.codex/skills/agent-bridge/SKILL.md" 644
put skills/codex/agents/openai.yaml "$HOME/.codex/skills/agent-bridge/agents/openai.yaml" 644
mkdir -p "$home/state" && chmod 700 "$home/state"

echo "Agent Bridge is installed. Open new Claude and Codex chats to load the skill."
echo "If Codex runs in a sandbox, allow it to write to $home (see README)."
