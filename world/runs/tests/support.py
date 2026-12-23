from world.models import Location, Run, WorldEvent
from world.scenario_contract import BOOTSTRAP_RULESET_ID
from world.v3.hotel import HotelSettings, HotelStart
from world.v3.persistence import create_run as create_declared_run


def create_run(*, person_count=12, seed=1, provider=None, guest_count=None):
    """Create a declared hotel, tagged as historical when a projection test needs it."""
    guests = guest_count or min(person_count, 12)
    run = create_declared_run(
        HotelStart(f"historical-projection-{seed}", 18 * 3600, guests, 4, 2),
        HotelSettings(seed=seed),
    )
    fields = {"execution_version": Run.ExecutionVersion.V2,
              "provider_attempt_contract_version": None,
              "bootstrap_ruleset": BOOTSTRAP_RULESET_ID,
              "history_contract_version": 1,
              "history_coverage_from": run.simulation_time,
              "history_coverage_through": run.simulation_time,
              "history_coverage_through_sequence": 1}
    if provider is not None:
        fields["provider"] = provider
    Run.objects.filter(pk=run.pk).update(**fields)
    for field, value in fields.items():
        setattr(run, field, value)
    for location in run.locations.all():
        Location.objects.filter(pk=location.pk).update(
            map_geometry={"x": float(location.x), "y": float(location.y), "width": 80, "height": 55},
        )
    WorldEvent.objects.create(
        run=run, sequence=1, simulation_time=run.simulation_time,
        kind="simulation_started", actors=["system"], payload={},
    )
    return run
