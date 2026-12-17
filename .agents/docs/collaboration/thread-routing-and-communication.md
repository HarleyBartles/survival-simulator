# Thread routing and communication

## Verify the destination every time

Before any cross-session message:

1. Identify the intended owner and session title from the current roster.
2. Refresh the live Codex session/thread list and select the entry with that exact title and owner.
3. Save the returned ID as `target_thread_id` and read metadata using that exact value.
4. Require metadata to return the same ID and title, and confirm the owner/title pair against the roster.
5. Send using the unchanged `target_thread_id`, then confirm the result's `threadId` is identical.

If metadata is absent or either value differs, do not send. Refresh and resolve the entry again or ask for help. Never infer a recipient from stage number, card path, session ordinal, an old message or a copied ID.

## Message scope

Send a peer message only for an authorized concrete dependency or handoff. Ordinary progress belongs in the manager thread. Keep the message concise and actionable: exact artifact and evidence, what operation depends on it, boundary, and next checkpoint. Use the designated model and reasoning settings in tool arguments, not the message body.

For Codex thread-message tools, set `model: "gpt-6-luna"` and `thinking: "medium"` in the tool arguments when the tool supports those fields. Do not put these settings in the user-visible message.

## Falsifiable routing check

For a fixture-based process check, a positive case routes the freshly listed target ID unchanged through metadata read and send, validates the matching title, and confirms the same ID in the send result. A negative case supplies a stale ID whose metadata resolves to a different title; assert the process aborts before calling the sender (`send_calls == 0`). Never run the negative case by sending a live message.

## Procedure

Use the [assign and unblock a session playbook](../../playbooks/collaboration/assign-and-unblock-session.md) for an authorized peer handoff. For live roster and card paths, consult [shared records and dashboard](shared-records-and-dashboard.md).
