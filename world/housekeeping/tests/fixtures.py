from world.codex import StaffWorkName
from world.models import Run, StaffTask
from world.services import create_run as _create_run


class HousekeepingTestFixtureMixin:
    @staticmethod
    def _rewind_fixture_run(run, simulation_time):
        # These focused fixtures start at an earlier synthetic clock than the
        # persisted live-start baseline, so they cannot claim continuous history.
        run.simulation_time = simulation_time
        run.history_contract_version = None
        run.history_coverage_from = None
        run.history_coverage_through = None
        run.history_coverage_through_sequence = None
        run.save(update_fields=["simulation_time", "history_contract_version",
                                "history_coverage_from", "history_coverage_through",
                                "history_coverage_through_sequence"])


def create_run(*args, **kwargs):
    """Create a legacy fixture for service tests unless they opt into v1 explicitly.

    Most tests in this module exercise established simulation mechanics through
    direct service calls. Version-1 provider work requires the same fenced owner
    context supplied by the runtime worker, so those cases live in the dedicated
    provider-attempt history tests instead of silently bypassing that contract.
    """
    run = _create_run(*args, **kwargs)
    Run.objects.filter(pk=run.pk).update(provider_attempt_contract_version=None)
    run.provider_attempt_contract_version = None
    return run


def _add_room_cleaning_fixture(run, target=None):
    if target is None:
        target = run.locations.filter(party_code__gt="").order_by("code").first()
    run.simulation_time = 12 * 3_600
    run.history_contract_version = None
    run.history_coverage_from = run.history_coverage_through = None
    run.history_coverage_through_sequence = None
    run.save(update_fields=["simulation_time", "history_contract_version", "history_coverage_from",
                            "history_coverage_through", "history_coverage_through_sequence"])
    return StaffTask.objects.create(
        run=run, code=f"fixture-clean:{target.code}",
        template_code=StaffWorkName.GUEST_ROOM_CLEANING.value,
        status=StaffTask.Status.AVAILABLE, target=target,
        available_at=run.simulation_time, expires_at=run.simulation_time + 86_400,
    )
