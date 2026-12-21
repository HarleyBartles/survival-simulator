# ADR-0037: Model reception as a capacity-limited staffed service

- Status: Proposed
- Date: 2026-12-12
- Related: [ADR-0027](0027-event-scoped-personal-evidence-identity.md) for delivered reception Evidence; preserves its identity and ownership rules; [ADR-0030](0030-active-role-obligations-for-demand-backed-work.md), [hotel accommodation, sleep and management coverage](../v2/hotel-accommodation-sleep-and-coverage.md)

## Context

The simulation has self-service information boards and a role-specific room-visit consent exchange, but it does not model a guest requesting help from a receptionist. The v2 roadmap's Stage 7b specified limited capacity, observed busyness, personal patience, wait/leave/return decisions, actual delivery or timeout, and personal history. The user authorized transferring that complete scope to accommodation Stage 2a after v2 Stage 7a.3c closes. Staff accommodation is a later Stage 2b consumer.

The first controlled query asks for the latest road report. Staff may hold a scenario-delivered, source-linked report; a guest may have only old or incomplete information. The engine must not give the receptionist global knowledge or grant every guest an answer because a world event exists. A report is evidence of what was reported at its effective time, not proof of current road truth. Existing `RoomVisitRequest` is consent-specific and must not become a generic request abstraction. Existing meal queues are a separate service domain.

The later Stage 6 roster-first capacity study compares one versus two on-duty Receptionists on each shift and requires matching service slots. PR #312 implemented `Run.reception_service_capacity` as a persisted per-Run setting with default `1` and supported values `1` and `2`, exposed it through create/detail and READY-only settings APIs, and froze it after start. Reception service tests cover the one/two-slot limit, distinct eligible Receptionists, FIFO starts, underfilled capacity with one worker, and exact-time completion/replay. These are implementation mechanics, not a roster-first study or a calibrated capacity result. Current source has no separate finite reception queue cap; the service capacity limits requests in service, while other requests remain queued.

## Options considered

- Keep reception as a fixed single-slot desk. This preserves the current default behavior but cannot match the Stage 6 one-versus-two Receptionist treatment, so that arm must remain deferred.
- Make concurrent service capacity a named, persisted Run setting, defaulting to one, with each active request occupying one slot and requiring its own eligible Receptionist. This preserves ordinary-run behavior while permitting a bounded one-versus-two study comparison; it requires explicit configuration, lifecycle and concurrency verification.

## Decision

Use a reception-specific persisted inquiry need, service request and response lifecycle. A queue attempt references its unresolved inquiry; leaving or timing out closes only that attempt, while a delivered answer resolves the inquiry exactly once. A request records its owner, typed query, queue entry, stable order, status, causal events and relevant service task. Define reception service capacity as the maximum number of requests simultaneously in `IN_SERVICE`. Each service start occupies one slot and requires a distinct Receptionist who satisfies the existing role, task, location, schedule and availability rules at that start. Once work starts, existing completion semantics apply; configured capacity is a ceiling, not a guarantee that all slots are staffed or usable. Keep the effective capacity as a named, persisted Run input with default `1`; allow the initial Stage 6 comparison values `1` and `2`. A user may edit it only while the Run is `READY`; it freezes when the Run starts. Omission and existing Runs retain effective value `1`, preserving ordinary behavior. The setting does not create requests, staff, tasks, or automatic work. The durable queue remains FIFO by actual entry time and stable persisted sequence. Queue capacity is independent from service capacity and is not changed by this decision.

When multiple slots are open, only the FIFO prefix of queued requests that fits those slots may be offered or accepted in one frozen decision boundary. Starts are still validated and applied in FIFO order, advancing the front after each successful start. Each Receptionist may own at most one active service task, so spare service capacity does not let one worker serve multiple guests at once.

At queue entry, the requester may receive only a modeled, privacy-safe observation of whether the desk appears busy and how many people are ahead. This is a snapshot of that person's experience, not global live queue knowledge. Queue changes do not wake unrelated people. A requester can wait until their bounded personal patience deadline or leave and pursue another eligible action. Leaving closes their current queue entry; returning later creates a new entry. A timeout, unavailable service, departure and completed delivery remain distinct causal outcomes.

At completion, the receptionist may deliver only the latest road report in their own Evidence, with its effective time and source. The wording is explicitly limited to the latest report they know, not current road truth. If they have no report, they deliver an explicit no-current-update result. The engine atomically closes the request, records completion and adds new owner-scoped Evidence for the requester, retaining source and effective-time provenance while setting learned time to delivery. A later world update does not mutate that belief. The service layer does not use an SLM to generate or repair answer content.

## Consequences

- Reception semantics remain independent from room-visit consent, meal service and self-service notice reading.
- Actual request delivery, personal knowledge and causal history can be inspected and replayed without omniscient state transfer.
- Staff schedules, breaks, competing pressure-backed activities and persisted role work affect capacity and waiting.
- Queue order, service duration and patience policy are explicit, replayable tuning inputs. Early mechanics runs do not calibrate population behavior.
- The default of one preserves the existing ordinary-run behavior; it is a compatibility baseline, not evidence that one slot is optimal. Capacity two enables a bounded future comparison only; outcomes require the separately reviewed Stage 6 study and do not establish a universal staffing rule.
- Run configuration and replay must use the persisted effective capacity, not infer it from roster counts or a mutable default. A capacity-two Run can realize less than two concurrent services when eligible Receptionists are unavailable.
- The first road-status query is a controlled use case. This decision does not add general hotel questions, reception briefing, language generation, source credibility learning, staff accommodation or sharing; these remain later slices.
- Same-time service completion, patience timeout, break closure and shift transitions require a documented stable phase order and exact-tie tests.

## Review conditions

Keep this ADR Proposed until the remaining Run restart/reconstruction behavior is verified and an independent exact-head review finds no actionable privacy, eligibility or duplicate-delivery defect. Merged tests already cover capacity `1` and `2`, two distinct eligible Receptionists, FIFO starts with excess requests queued, one-worker underfill, the READY-only edit/freeze-on-start contract, default-one compatibility, owner-only observations, delivered Evidence, exact-once completion and exact-time completion/replay. There is no finite reception queue cap to configure or vary; service capacity only limits concurrent service. Any behavior or default claim beyond the compatibility mechanics requires separate empirical evidence. This ADR does not authorize or report a capacity study.
