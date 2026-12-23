from world.models import Run
from world.scenario import create_storm_hotel_run as _create_run


def create_run(*args, **kwargs):
    """Use persisted legacy Runs for historical projection API tests.

    The fixture is intentionally separate from the v3 Run creation API because
    these tests exercise persisted historical records and projection behavior.
    """
    run = _create_run(*args, **kwargs)
    Run.objects.filter(pk=run.pk).update(provider_attempt_contract_version=None)
    run.provider_attempt_contract_version = None
    return run
