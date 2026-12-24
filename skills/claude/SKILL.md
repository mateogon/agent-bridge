---
name: agent-bridge
description: "Coordinate with Codex in either direction. Use for Agent Bridge invitations, Codex handoffs, monitoring, questions, review and replies."
---

# Agent Bridge in Claude Code

Read `~/.agent-bridge/PROTOCOL.md` first. Follow it as coordinator or worker. Use the local host session UUID from bridge whoami. The user's instructions take priority.

## Receive from Codex

For a new invitation run the join command with --wait 180 in background Bash from the agreed project. Immediately show the bridge whoami UUID in this session so the coordinator can verify it. If this chat was created for the invitation, rename it to the returned title with `set_session_title` (session_id `self`). Never name a chat after Agent Bridge. Keep the name of an existing chat. On timeout read the same job or report the missing confirmation. For an existing pair read the job directly. Verify the assignment and send ACK and RUNNING. Check for NOTE or cancellation at milestones. Send evidence through DONE.

## Reach Codex

- To start a job, pass `start --title "Project: topic"` with the real work. Add `--peer UUID` for a verified existing Codex chat, then run `notify`. For a new Codex chat, give the user the returned invitation, unchanged, in a code block to paste as its first message in the same project. Compare the UUID that Codex shows with JOIN before you bind it.
- Before ending a turn to await input on a paired job, send BLOCKED if you need a decision. From the project root start `"$B" listen JOB --timeout 1800` with Bash in the background. This gives Codex a way to wake this session without UI. Do the same while waiting for verification if a reply is expected.
- On a listener notice, read and verify the job, then run `"$B" received JOB --seq N` with the notice sequence. Read all intervening events and rearm at the next pause. On timeout check the job first. Stop when closed. A receipt never grants permission or changes task status.
- Verify the exact Codex thread UUID from the user's link, a confirmed prior pairing or the target's bridge whoami. Check the project and current work with `~/.agent-bridge/bin/codex-status UUID`. Never guess the most recent thread. Use a new dedicated chat only when requested, with the host's normal permission settings. Never run codex exec resume on a live Desktop chat.
- Send progress as NOTE alone. When Codex is monitoring with wait, it already receives the events. Only if a sleeping peer needs to act, use `"$B" notify JOB` once. Respect seen, waiting, pending, queued, submitted and closed as described in PROTOCOL.md. Do not resend per milestone or call codex-send directly. A notice cannot change the job state.
- Use bridge wait in background Bash for a reply. If you coordinate, inspect the evidence before VERIFIED. If you execute, leave scope decisions with the coordinator and the user.
