import json

import pytest
from django.core.management import call_command


@pytest.mark.integration
def test_two_hour_timing_evaluation_writes_external_measurements(tmp_path):
    output_dir = tmp_path / 'timing-evaluation'

    call_command('evaluate_timing_models', '--seed', '61308', '--horizon-seconds', '7200',
                 '--repeats', '1', '--model', 'event_driven', '--output-dir', str(output_dir))

    calm_rows = [json.loads(line) for line in (output_dir / 'runs.jsonl').read_text().splitlines()]
    encounter_rows = [json.loads(line) for line in
                      (output_dir / 'comparisons.jsonl').read_text().splitlines()]
    boundary_profiles = [json.loads(line) for line in
                         (output_dir / 'boundary_profiles.jsonl').read_text().splitlines()]
    summary = json.loads((output_dir / 'summary.json').read_text())

    assert len(calm_rows) == 1
    assert calm_rows[0]['simulated_seconds'] == 7200
    assert calm_rows[0]['scripted_choice_count_jev_equivalent'] > 0
    assert len(calm_rows[0]['outcomes']['people']) == 100
    assert calm_rows[0]['boundary_gap_distribution']['boundary_count'] > 0
    assert calm_rows[0]['decision_batch_distribution']['total_decisions'] == calm_rows[0]['scripted_choice_count_jev_equivalent']
    assert boundary_profiles[0]['boundaries']
    assert len(encounter_rows) == 7
    assert summary['seed'] == 61308
    assert summary['horizon_seconds'] == 7200
    assert 'database disk usage' in ' '.join(summary['measurement_limits'])
