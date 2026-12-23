# ADR-0069: Pause and resume v3 Runs through durable fenced commands

- Status: Accepted
- Date: 2026-12-23
- Supersedes: None
- Amends: ADR-0060

## Context

V3 Runs already execute durable commands through one SQL-serialized, fenced worker. The application exposes pause and resume routes, but the v3 lifecycle did not implement them. A local auto-advance toggle only stops that browser's command submission and cannot represent durable Run state or survive reload and worker replacement.

## Options considered

- Keep pause as a client-only auto-advance toggle. This is simple but cannot pause a Run durably, coordinate other clients, or survive browser reload.
- Change Run status directly in the HTTP request. This does not share the serialized worker boundary and can race an accepted simulation command.
- Enqueue pause and resume as existing RunCommand kinds and commit each transition with its receipt under the Run fence. This composes with queue order, idempotency and recovery while keeping HTTP handlers as submitters.

## Decision

V3 pause and resume are durable, idempotent RunCommands executed by the current fenced worker. A pause is ordered after every command accepted before it. Once a pause is queued, HTTP submission rejects later advance and resolve commands. The worker atomically stores the paused Run status and completed pause receipt at that boundary. The simulation clock does not advance for the transition.

Resume is accepted only for a paused v3 Run. The worker atomically stores running status, any requested observation-end update, and the completed resume receipt without advancing simulation time. A null observation end clears a reached bound; a non-null value must be an integer later than the current simulation time. An active observation end cannot be changed before it is reached. If no observation end is active, resume may set one. Each advance is capped at the observation end, processes events due exactly at that time, then pauses the Run and completes the boundary receipt. Resume after that boundary requires a later end or an explicit null to continue without one. Resume does not automatically advance the Run. A client or operator must submit an advance command.

Worker shutdown or restart does not change simulation status. A replacement worker preserves paused state and waits for a resume command. V2 Runs remain historical and reject pause/resume. Complete Runs reject both transitions.

## Consequences

- Pause/resume status and receipt survive API and worker replacement and cannot be written by a stale fenced owner.
- The UI distinguishes durable Run pause from stopping its local auto-advance loop and waits for a terminal command receipt before reporting success.
- Pause is ordered after earlier accepted commands; it does not cancel an in-flight provider call or boundary. New advances and resolves are rejected while paused or while a pause command is pending.
- An observation end is an inclusive simulated-time boundary. The worker never commits a boundary after it, and the Run is durably paused once it is reached.
- Status transitions increment Run revision but do not change simulation time or domain history.
- No new persistence table or simulation runtime is required. Health and worker readiness remain separate operational observations; this ADR does not define a simulation stop command.
