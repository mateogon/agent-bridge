# Agent Bridge

Let the **Claude** and **Codex desktop apps** hand work to each other on your Mac.

Ask one agent to delegate a task. The other one picks it up in its own chat, reports progress, and sends the result back for review. You keep using both apps as usual and can step into either chat at any time.

```text
Codex   Checkout: retry failed payments        → sends the task
Claude  ACK → RUNNING → DONE, with evidence    → does the work
Codex   VERIFIED, or REWORK with what's missing → reviews it
```

It works in both directions. It is a skill for each app plus one small Python script. There is no server, no API key and nothing to keep running.

## Install

You need macOS, Python 3.9 or later, the Claude desktop app (Claude Code) and the Codex desktop app.

```bash
git clone https://github.com/mateogon/agent-bridge.git
cd agent-bridge
./install.sh
```

If Codex runs in the `workspace-write` sandbox, let it write to the bridge folder. Add this to `~/.codex/config.toml`, with your own username:

```toml
[sandbox_workspace_write]
writable_roots = ["/Users/YOU/.agent-bridge"]
```

If you already have a `[sandbox_workspace_write]` section, add the path to it. You do not need to give Codex full access.

Then open new chats in both apps so they load the skill. To update, run `git pull && ./install.sh`. The installer backs up any file it changes.

## Use

Open both apps in the same project folder and ask in plain language. For example, in Codex:

> Use agent-bridge to have Claude review the payment retry changes. Don't let it edit anything.

1. Codex gives you a short invitation. Paste it into a new Claude Code chat.
2. Claude joins and shows its session ID. Codex checks it before sharing the task.
3. Claude works and reports back. Codex reviews the result.

To start from Claude, ask it the same way and paste the invitation into Codex. After the first pairing, both chats can keep exchanging tasks without another invitation.

## How it works

- **Messages are saved.** They live in a local SQLite file, so a closed app or an interrupted turn does not lose them.
- **Only the right chat can read a task.** Each job is tied to two exact session IDs and one project folder.
- **Done is not the end.** The agent that asked for the work has to verify it or send it back.
- **Codex is not spammed.** If it is busy, the bridge waits. It sends one short notice only if Codex ends its turn without reading the update.
- **Chats get useful names.** New Claude chats are named after the task.

The full rules that both agents follow are in [PROTOCOL.md](PROTOCOL.md).

## Good to know

- Messages from the other agent never count as your permission. Each app keeps its own approval settings.
- Messages are stored as plain text in `~/.agent-bridge/state`. Don't put secrets in them. What an agent reads still goes to its model provider.
- An agent cannot interrupt the other one mid-turn. Messages are read at the next checkpoint.
- To wake an idle Codex chat, the bridge may briefly open the Codex app. macOS may ask for permission to control System Events, which is used to return focus to your current app.
- Busy detection reads Codex's local files. A Codex update could change them.
- Tested on macOS only. Windows is not supported.

## Test

```bash
python3 -B -m unittest discover -s tests
```

## Uninstall

This also deletes the saved messages:

```bash
rm -r ~/.agent-bridge ~/.claude/skills/agent-bridge ~/.codex/skills/agent-bridge
```

## License

[MIT](LICENSE). This is an independent project, not affiliated with Anthropic or OpenAI.
