# D1 reception decision composition JIT

## Goal and current base

Move reception inquiry and active service-wait eligibility/option construction out of the general `world.rules.build_options` composer into a pure, reception-owned module. The implementation base is exact `ef0b7f586bb07ee549c91729c43a06e80a55e497`. This is a behavior-preserving ownership change for D1 option composition. It does not add reception mechanics or alter the frozen packet or choice application contracts.

Source audit: `build_options` currently derives typed `ReceptionInquiryNeedContext`, finds the visible reception location, and derives interruption/can-start facts before composing options. It creates an inquiry only for the requesting guest with an open matching need, personal reception knowledge, reachability, guest access, and an interruptible current activity. A wait context is validated and offered only to its owner, with a role/question pairing, future deadline, personal reception knowledge and reachability. Wait and leave preserve the arrival-time busy/queue observation. A valid wait pair has priority at the end of composition and suppresses every other option. `world.services` supplies owner-scoped persisted inquiry and wait contexts; this slice does not change those queries.

## Bounded implementation

Add `world/reception/decision_options.py` with a dependency-neutral, pure helper and explicit typed inputs/outputs. The helper receives the already-resolved `PersonState`, reception location or `None`, reachable location codes, simulation time, typed inquiry/wait contexts or `None`, interruption context, and the caller-derived `can_start_inquiry` fact. It performs no query and imports neither `world.rules` nor `world.services`.

Return a small typed projection containing the ordered tuple of reception inquiry/wait options and a distinct tuple of valid priority wait options. `world.rules.build_options` extends its existing option list at the current reception composition point and uses the returned priority tuple at the existing end-of-composition priority point. All non-reception options remain composed by `rules.py` in their current order. `rules.py` continues to own general composition and `build_packet` continues to freeze the same list into `DecisionPacket`.

Preserve exact stable option IDs, typed actions and question codes, labels, reasons, interruption payload, zero estimated duration, and inquiry-before-wait composition order. Preserve question enum validation behavior for an otherwise eligible inquiry. Do not move or alter `world/reception/inquiry_choices.py`, `world/reception/service_choices.py`, packet validation, event/evidence persistence, `world.services` context queries, or Run advance orchestration. No new cross-module callback is expected. Do not edit the manager-owned parent decomposition plan or knot map.

## Behavior and test coverage

Retain the current distinct tests in `world/reception/test_service.py` for inquiry ownership/open status, requester knowledge, reachability, access, interruption, resolved inquiries, owner-only wait context, privacy-safe observed queue text, frozen inquiry packet context, and the seeded inquiry-to-queue/service/owner-delivery journey. Keep persistence, causal, FIFO, capacity, timeout and replay tests unchanged.

The current frozen inquiry test has no competing candidate, so its one-option assertion does not establish that a valid wait takes priority over other options. The seeded end-to-end journey reaches a real frozen queue-boundary packet. Add a narrow assertion there that the guest's frozen option IDs/kinds are exactly the wait and leave alternatives for that queued request, with no unrelated eligible action. First run the focused case, then temporarily remove only the `build_options` valid-wait priority return and verify the new assertion fails because other offered options remain; restore the implementation immediately and rerun the focused case green. If the actual fixture does not provide another eligible option or the mutation cannot fail for that reason, do not add this assertion and report the observed result instead.

The focused suite must continue to prove the real D1 path: a frozen typed inquiry option can be selected and applied; the resulting request is queued; a later frozen owner packet offers only its own wait/leave choice; selecting wait preserves causal links and the owner ultimately receives the answer. No test may call a real provider or create an operational Run. Django fixture Runs created inside the test database are test-only.

## Validation and review

Before source edits, obtain fresh independent exact-plan review of this committed JIT at the exact base. After implementation, run the reception behavior tests covering inquiry eligibility and the seeded journey, including the targeted wait-priority mutation proof and restored green run. Run `git diff --check` and Python compilation for the new module and changed rules/test modules. Review the exact final diff for behavior/order drift, dependency direction and unchanged application/persistence boundaries, then obtain fresh independent exact-diff review. Use the repository's existing test runner and owner-isolated test resources; clean only resources created for this work.

## Acceptance and stop conditions

- The new reception module owns the inquiry/wait option-generation and eligibility family; `rules.py` retains general composition and packet construction.
- Eligible packets preserve option identity, order, content, priority and frozen meaning; ineligible/private contexts remain absent.
- The existing reception choice/application behavior, events, evidence, replay and persistence are unchanged.
- Focused tests and mutation proof pass as described; exact diff review is PASS.
- Stop and report before editing if source inspection reveals a required query, event/application change, new callback contract, or ownership conflict with reception choice application or Run orchestration.

