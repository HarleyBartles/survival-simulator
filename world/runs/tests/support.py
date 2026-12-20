from world.models import Run
from world.services import create_run as _create_run


def create_run(*args, **kwargs):
    """Use legacy Runs for direct-service fixtures in Run API tests.

    HTTP-created Runs and provider-attempt tests cover the version-1 contract.
    These fixtures predate runtime ownership and exercise unrelated API/service
    behavior through direct calls.
    """
    run = _create_run(*args, **kwargs)
    Run.objects.filter(pk=run.pk).update(provider_attempt_contract_version=None)
    run.provider_attempt_contract_version = None
    return run
