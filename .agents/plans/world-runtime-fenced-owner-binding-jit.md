# Reject an unbound runtime in a fenced Run operation

Status: implementation JIT. Exact base: `main@24f22bd1ce7190bb258e6068c2951d96e681beec`.

## Objective and source evidence

Keep the process-local runtime identity consistent with the current Run owner and fencing generation before SimPy advances. ADR-0053 allows one current fenced owner to retain an environment for a Run; ADR-0058 keeps that owner shared across domain operations while SQL remains authoritative.

At this base, `world/run_runtime.py::RunRuntime.assert_current` checks owner identity only when `self.owner_id` is non-null. `world/runtime/advance.py::prepare_advance_boundary` supplies the current caller's owner and fencing generation to that check before `RunRuntime.advance_one_boundary` steps SimPy. `world/services.py::advance_run` verifies the current SQL lease for an owned call, but does not require a supplied runtime to carry the same owner identity. Thus an unowned runtime can be accepted as the cache for a fenced operation. The ordinary `RunRuntimeWorker._execute` construction path is correctly bound; this plan does not claim a current production worker creates or transfers an unowned runtime. The defect is the fail-open mixed-identity input accepted at the service/runtime boundary.

## Bounded correction

Change only `RunRuntime.assert_current` to require the runtime's `(owner_id, fencing_generation)` pair to equal the pair supplied by the caller. An unowned direct runtime remains usable when both supplied values are `None`. A runtime constructed for an owner remains usable only for that exact owner and generation. Do not implicitly bind/adopt an unowned runtime, change lease acquisition, SQL transaction/fencing, command receipts, profiler selection, reconstruction, or service signatures.

## Behavior acceptance

Add a focused test beside engine/runtime behavior coverage in `world/test_engine.py`, using the existing finite shared-resource snapshot:

- A correctly bound runtime can advance with its matching owner and fencing generation.
- An unowned runtime presented with a fenced owner raises before the SimPy environment advances and before an engine state is yielded. The pre-change implementation must fail this case by entering the engine.
- An unowned direct runtime with no owner/fence context can still advance.

Exercise `RunRuntime.advance_one_boundary`, not only the assertion helper, so the test proves the guard protects the actual stepping operation. Compare observable simulation time and yielded boundary state to show no boundary ran on the rejected call. Do not assert private SimPy queue state or implementation shape. Existing worker takeover, revision-fence, committed-delivery and profiler rebuild coverage remains unchanged.

## Scope and gates

No API, model, migration, provider/model call, live Run, domain policy, event, transaction, worker, or resource setup changes. Run the focused behavior test and applicable source checks; obtain a fresh exact-plan review before source edits and a fresh exact-diff review after implementation. Prove the new negative case fails on the unchanged guard for the intended reason, then passes with the correction. Preserve existing unowned direct/rebuild behavior and matching owned-worker behavior.

If review or source evidence shows that ownerless runtime adoption under a supplied fencing context is an intentional contract, stop before source edits and record that precise contract decision. Otherwise this is a fail-closed ownership correction with no product behavior change.
