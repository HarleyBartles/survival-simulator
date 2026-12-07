import pytest

from simulation.domain.versions import (CURRENT_SIMULATION_VERSION, SUPPORTED_SIMULATION_VERSIONS,
                                         scenario_for_version)
from simulation.services import create_run
from simulation.models import SimulationRun


def test_new_runs_start_with_version_three_and_serializable_event_schedule():
    state = scenario_for_version(CURRENT_SIMULATION_VERSION, 41)

    assert state['version'] == CURRENT_SIMULATION_VERSION
    assert CURRENT_SIMULATION_VERSION == max(SUPPORTED_SIMULATION_VERSIONS)
    assert state['schedule']
    assert state['configuration']['repeat_wait_seconds'] == 900
    assert state['configuration']['rest_seconds'] == 3600
    assert state['configuration']['eating_seconds'] == 1200
    assert state['configuration']['downtime_seconds'] == 600
    assert state['configuration']['interaction_seconds'] == 30
    assert all({'id', 'time', 'kind', 'subject', 'payload'} <= event.keys()
               for event in state['schedule'])
    assert 'scheduled_events' not in state


@pytest.mark.django_db(transaction=True)
def test_default_run_uses_the_latest_registered_rules():
    run_id = create_run(42)
    run = SimulationRun.objects.get(pk=run_id)

    assert run.initial_state['version'] == CURRENT_SIMULATION_VERSION
    assert run.checkpoint['version'] in SUPPORTED_SIMULATION_VERSIONS
