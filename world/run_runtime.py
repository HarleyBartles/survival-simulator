"""A Run's single-owner, process-local simulation runtime."""

from world.engine import EngineRuntime


class RunRuntime:
    def __init__(self, *, run_id, revision, snapshot, intention_completion_handler=None,
                 owner_id=None, fencing_generation=None, engine_context=None):
        self.run_id = run_id
        self.revision = revision
        self.owner_id = owner_id
        self.fencing_generation = fencing_generation
        self.engine_context = engine_context
        self.initial_snapshot = snapshot
        self.engine = EngineRuntime(
            snapshot, intention_completion_handler=intention_completion_handler,
        )
        self.invalidated = False

    @property
    def state(self):
        return self.engine.state if self.engine.state is not None else self.initial_snapshot

    @property
    def environment(self):
        return self.engine.environment

    def assert_current(self, *, run_id, revision, owner_id=None, fencing_generation=None):
        if self.invalidated:
            raise RuntimeError("Run runtime has been invalidated")
        if self.run_id != run_id or self.revision != revision:
            raise RuntimeError("Run runtime does not match the committed Run revision")
        if self.owner_id is not None and (
                self.owner_id != owner_id or self.fencing_generation != fencing_generation):
            raise RuntimeError("Run runtime belongs to a stale owner generation")

    def advance_one_boundary(self, *, run_id, revision, owner_id=None, fencing_generation=None):
        self.assert_current(
            run_id=run_id, revision=revision, owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
        if self.engine_context is not None:
            self.engine_context["revision"] = self.revision
            self.engine_context["simulation_time"] = self.state["simulation_time"]
        return self.engine.advance_one_boundary()

    def mark_committed(self, revision):
        if self.invalidated:
            raise RuntimeError("Cannot retain an invalidated Run runtime")
        self.revision = revision

    def reconcile_committed_meal_preparations(
        self, projection, *, source_revision, owner_id=None, fencing_generation=None,
    ):
        """Apply a kitchen-owned committed projection to this Run's paused engine."""
        if projection.run_id != self.run_id:
            raise RuntimeError("Committed kitchen projection belongs to another Run")
        if projection.revision != source_revision + 1:
            raise RuntimeError("Committed kitchen projection has an unexpected Run revision")
        if (projection.owner_id != owner_id
                or projection.fencing_generation != fencing_generation):
            raise RuntimeError("Committed kitchen projection belongs to another owner generation")
        duplicate_delivery = self.revision == projection.revision
        self.assert_current(
            run_id=projection.run_id,
            revision=projection.revision if duplicate_delivery else source_revision,
            owner_id=owner_id,
            fencing_generation=fencing_generation,
        )
        try:
            self.engine.deliver_committed_meal_preparations(projection)
            if not duplicate_delivery:
                self.mark_committed(projection.revision)
        except Exception:
            self.invalidate()
            raise

    def invalidate(self):
        self.invalidated = True
        self.engine.discard()
