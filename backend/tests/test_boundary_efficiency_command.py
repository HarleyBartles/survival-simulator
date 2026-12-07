from simulation.management.commands.evaluate_jev_boundary_efficiency import tracked_trial_cost


def test_boundary_cost_reconciles_reported_usage_and_estimates_when_usage_is_incomplete():
    trial = {'payloads': [{'state': 'small'}], 'usage_complete': True,
        'usage_records': [{'usage': {'input_tokens': 10, 'output_tokens': 1000}}],
        'attempts': [{}], 'usage': {'input_tokens': 10, 'output_tokens': 1000}}

    actual, source, estimate = tracked_trial_cost(trial, 0.042, 1.0)

    assert source == 'provider_reported_token_usage'
    assert actual == (10 * 0.042 + 1000 * 1.0) / 1_000_000
    assert actual > estimate

    trial['attempts'].append({})
    fallback, source, _ = tracked_trial_cost(trial, 0.042, 1.0)

    assert source == 'serialized_request_bytes'
    assert fallback == estimate
