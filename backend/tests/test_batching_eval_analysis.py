import json

from django.core.management import call_command

from simulation.batching_eval.analysis import (analyze, analyze_boundary_efficiency,
    render_boundary_efficiency_report, render_report)


MODES = ('ranked_context', 'grouped_control', 'ranked_grouped_control',
         'grouped_shared', 'ranked_grouped_shared',
         'grouped_score_individual_choice', 'individual_score_grouped_choice')


def trial(boundary, mode, repeat, choice, model='jev-1.13', options=('stay', 'leave'),
          cost=0.001, duration=3):
    probability = 1.0
    return {'trial_id': f'{boundary}-{mode}-{repeat}', 'run_id': 'run-a',
            'moment_sequence': int(boundary), 'boundary_key': boundary,
            'unit_id': f'{boundary}:2:event:0', 'group_size': 2, 'repeat': repeat,
            'mode': mode, 'status': 'complete', 'elapsed_seconds': duration,
            'estimated_cost_usd': cost,
            'usage': [{'model': model, 'usage': {'input_tokens': 200, 'output_tokens': 5}}],
            'responses': [{'status': 200, 'payload': {'model': model}}],
            'answers': [{'request_id': '1:p1', 'option_id': choice,
                         'probabilities': {option: probability if option == choice else 0
                                           for option in options}},
                        {'request_id': '1:p2', 'option_id': choice,
                         'probabilities': {option: probability if option == choice else 0
                                           for option in options}}]}


def rated_trial(mode, scores, selected):
    row = trial('10', mode, 0, 'stay')
    answer = row['answers'][0]
    score_rows = [{'candidate_id': candidate_id, 'score': score}
                  for candidate_id, score in scores.items()]
    if mode == 'ranked_context':
        answer['evidence'] = {'context_rating': {'scores': score_rows},
                              'selected_candidate_ids': selected}
    else:
        answer['context_rating'] = {
            'scores': score_rows,
            'choice_context': {'selected_context': [{'id': candidate_id} for candidate_id in selected]},
        }
    return row


def paired_trials():
    rows = []
    for boundary in ('10', '20'):
        for repeat, choice in enumerate(('stay', 'leave')):
            rows.append(trial(boundary, 'individual', repeat, choice, cost=0.002, duration=5))
            for mode in MODES:
                rows.append(trial(boundary, mode, repeat, choice))
    return rows


def dataset_for(rows, include_plan=True):
    result = {'source_counts': {'boundaries': len({row['boundary_key'] for row in rows})}}
    if include_plan:
        result['evaluation_plan'] = [{'unit_id': row['unit_id'], 'mode': row['mode'],
                                      'repeat': row['repeat']} for row in rows
                                     if row.get('status') != 'excluded']
    return result


def test_analysis_pairs_same_decisions_and_clusters_interval_by_boundary():
    report = analyze(paired_trials(), dataset_for(paired_trials()), seed=3)

    grouped = report['conditions']['grouped_control']
    assert report['baseline_repeat_disagreement'] == 1.0
    assert grouped['matched_decisions'] == 8
    assert grouped['selected_choice_disagreement'] == 0.0
    assert grouped['difference_from_baseline_repeat'] == -1.0
    assert grouped['boundary_bootstrap_95_difference_interval'] == [-1.0, -1.0]
    assert grouped['total_variation_median'] == 0.0
    assert grouped['estimated_cost_usd'] == 0.004
    assert grouped['estimated_cost_reduction_vs_individual'] == 0.5
    assert report['quality_gate']['status'] == 'inconclusive'
    assert report['benefit_gate']['status'] == 'inconclusive'
    assert report['trial_coverage'] == {'boundaries': 2, 'decisions': 4}
    assert 'evidence is inconclusive' in report['recommendation'].lower()
    assert report['factorial_coverage']['meets_minimum'] is False
    assert '| grouped_control |' in render_report(report)


def test_analysis_excludes_model_and_option_mismatches_and_keeps_cost_unknown():
    rows = [trial('10', 'individual', 0, 'stay', model='jev-1.13'),
            trial('10', 'individual', 1, 'leave', model='jev-1.13'),
            trial('10', 'grouped_control', 0, 'stay', model='jev-1.14', cost=None),
            trial('10', 'grouped_control', 1, 'leave', model='jev-1.13',
                  options=('stay', 'leave', 'wait'), cost=None)]
    report = analyze(rows, dataset_for(rows), seed=4)

    assert report['conditions']['grouped_control']['matched_decisions'] == 0
    assert report['exclusions']['unmatched_model_pairs'] > 0
    assert report['exclusions']['unmatched_option_pairs'] > 0
    assert report['conditions']['grouped_control']['estimated_cost_usd'] is None
    assert report['quality_gate']['status'] == 'inconclusive'
    assert report['benefit_gate']['status'] == 'inconclusive'


def test_boundary_report_pairs_per_person_and_excludes_incomplete_trials():
    def boundary_trial(policy, key, repeat, choice, elapsed, tokens, *, status='complete'):
        return {'policy': policy, 'boundary_key': key, 'repeat': repeat, 'status': status,
            'elapsed_seconds': elapsed, 'time': 3600, 'provider_calls': 3,
            'group_members': [{'event_id': 'evt', 'request_ids': ['req-1']}],
            'unmatched_request_ids': [],
            'usage_complete': True,
            'attempts': [{}, {}, {}], 'usage': {'input_tokens': tokens, 'output_tokens': 4},
            'estimated_cost_usd': 0.01, 'fallbacks': [],
            'responses': [{'payload': {'model': 'jev-test'}}],
            'answers': {'req-1': {'option_id': choice}}}

    trials = [
        boundary_trial('individual', 'run:1', 0, 'stay', 2, 10),
        boundary_trial('grouped_score_grouped_choice', 'run:1', 0, 'leave', 1, 8),
        boundary_trial('individual', 'run:2', 0, 'stay', 4, 12),
        boundary_trial('grouped_score_grouped_choice', 'run:2', 0, 'stay', 3, 9),
        boundary_trial('grouped_score_grouped_choice', 'run:3', 0, 'leave', 0.5, 7,
                       status='incomplete'),
    ]

    report = analyze_boundary_efficiency(trials)
    grouped = report['policies']['grouped_score_grouped_choice']

    assert grouped['boundaries'] == 3
    assert grouped['complete_boundaries'] == 2
    assert grouped['completion_rate'] == 2 / 3
    assert grouped['failure_rate'] == 1 / 3
    assert grouped['incomplete_boundaries'] == 1
    assert grouped['elapsed_p50_seconds'] == 2
    assert grouped['elapsed_p95_seconds'] == 2.9
    assert grouped['provider_attempts'] == 9
    assert grouped['reported_input_tokens'] == 24
    assert grouped['estimated_cost_usd'] == 0.03
    assert grouped['paired_boundary_repeats'] == 2
    assert grouped['mean_choice_divergence_from_individual'] == 0.5
    assert report['incomplete_trials'] == 1
    assert '| grouped_score_grouped_choice |' in render_boundary_efficiency_report(report)


def test_boundary_report_marks_filtered_token_totals_as_incomplete():
    row = {'policy': 'individual', 'boundary_key': 'run:1', 'repeat': 0,
        'status': 'complete', 'provider_calls': 1, 'attempts': [{}],
        'usage_complete': False, 'usage': {'input_tokens': 0, 'output_tokens': 0},
        'estimated_cost_usd': 0.01, 'answers': {}}

    report = analyze_boundary_efficiency([row])
    rendered = render_boundary_efficiency_report(report)

    assert report['policies']['individual']['usage_incomplete_trials'] == 1
    assert 'Token totals may be partial' in rendered
    assert '| individual |' in rendered


def test_boundary_report_does_not_pair_different_models_or_memberships():
    baseline_model = {'policy': 'individual', 'boundary_key': 'run:1', 'repeat': 0,
        'status': 'complete', 'elapsed_seconds': 1, 'time': 60, 'answers': {'r1': {'option_id': 'stay'}},
        'group_members': [{'event_id': 'evt', 'request_ids': ['r1', 'r2']}],
        'unmatched_request_ids': [], 'responses': [{'payload': {'model': 'jev-a'}}]}
    different_model = {**baseline_model, 'policy': 'grouped_score_grouped_choice',
        'answers': {'r1': {'option_id': 'leave'}},
        'responses': [{'payload': {'model': 'jev-b'}}]}
    baseline_membership = {**baseline_model, 'boundary_key': 'run:2'}
    different_membership = {**different_model, 'boundary_key': 'run:2',
        'responses': [{'payload': {'model': 'jev-a'}}],
        'group_members': [{'event_id': 'evt', 'request_ids': ['r1', 'r3']}]}

    report = analyze_boundary_efficiency([
        baseline_model, different_model, baseline_membership, different_membership])

    grouped = report['policies']['grouped_score_grouped_choice']
    assert report['paired_boundary_policy_comparisons'] == 0
    assert grouped['paired_boundary_repeats'] == 0
    assert grouped['mean_choice_divergence_from_individual'] is None


def test_ranked_group_conditions_compare_against_ranked_individual_baseline():
    rows = []
    for repeat in (0, 1):
        rows.extend([
            trial('10', 'individual', repeat, 'stay'),
            trial('10', 'ranked_context', repeat, 'leave'),
            trial('10', 'ranked_grouped_control', repeat, 'leave'),
            trial('10', 'ranked_grouped_shared', repeat, 'leave'),
        ])

    report = analyze(rows, dataset_for(rows), seed=9)

    assert report['conditions']['ranked_grouped_control']['baseline_mode'] == 'ranked_context'
    assert report['conditions']['ranked_grouped_control']['selected_choice_disagreement'] == 0
    assert report['conditions']['ranked_grouped_shared']['selected_choice_disagreement'] == 0


def test_factorial_effects_separate_score_and_choice_changes_and_interaction():
    rows = []
    outcomes = {
        'ranked_context': ('stay', 'stay'),
        'grouped_score_individual_choice': ('stay', 'stay'),
        'individual_score_grouped_choice': ('stay', 'stay'),
        'ranked_grouped_control': ('leave', 'leave'),
    }
    for mode, choices in outcomes.items():
        row = trial('30', mode, 0, choices[0], duration=4)
        row['answers'][1]['option_id'] = choices[1]
        rows.append(row)

    report = analyze(rows, dataset_for(rows))

    assert report['factorial_effects']['score_effect']['mean_boundary_effect'] == 0.5
    assert report['factorial_effects']['choice_effect']['mean_boundary_effect'] == 0.5
    assert report['factorial_effects']['interaction']['mean_boundary_effect'] == 1
    assert report['factorial_effects']['interaction']['complete_paired_decisions'] == 2


def test_quality_failure_uses_matching_ranked_baseline_without_claiming_context_drift_is_batching():
    rows = []
    for boundary in ('10', '20'):
        for repeat in (0, 1):
            rows.extend([
                trial(boundary, 'individual', repeat, 'stay'),
                trial(boundary, 'ranked_context', repeat, 'stay'),
                trial(boundary, 'grouped_control', repeat, 'stay'),
                trial(boundary, 'grouped_shared', repeat, 'stay'),
                trial(boundary, 'ranked_grouped_control', repeat, 'leave'),
                trial(boundary, 'ranked_grouped_shared', repeat, 'leave'),
            ])

    report = analyze(rows, dataset_for(rows), seed=9)

    assert report['quality_gate']['status'] == 'fail'
    assert report['quality_gate']['compared_modes'] == [
        'grouped_score_individual_choice', 'individual_score_grouped_choice',
        'ranked_grouped_control']
    assert report['conditions']['ranked_context']['selected_choice_disagreement'] == 0
    assert report['conditions']['ranked_grouped_control']['difference_from_baseline_repeat'] == 1


def test_analysis_reports_grouped_score_and_top_twenty_drift_separately():
    candidates = [f'candidate-{index:02d}' for index in range(25)]
    individual_scores = {candidate: 3 if index < 20 else 0
                         for index, candidate in enumerate(candidates)}
    grouped_scores = {candidate: 3 if index >= 5 else 0
                      for index, candidate in enumerate(candidates)}
    rows = [rated_trial('ranked_context', individual_scores, set(candidates[:20])),
            rated_trial('ranked_grouped_control', grouped_scores, set(candidates[5:]))]

    report = analyze(rows, dataset_for(rows), seed=3)

    grouped = report['score_context_diagnostics']['ranked_grouped_control']
    assert grouped['paired_person_decisions'] == 1
    assert grouped['common_candidates_median'] == 25
    assert grouped['candidate_score_mean_absolute_difference'] == 1.2
    assert grouped['selected_top20_jaccard_mean'] == 0.6
    assert '| ranked_grouped_control | 1 | 25.000 | 1.200 |' in render_report(report)


def test_one_boundary_has_no_bootstrap_interval_and_failure_is_visible():
    rows = [trial('10', 'individual', 0, 'stay'),
            trial('10', 'grouped_control', 0, 'stay')]
    rows[-1]['status'] = 'failed'
    rows[-1]['error'] = {'code': 'invalid_answer'}
    report = analyze(rows, dataset_for(rows))

    assert report['failed_trials'] == 1
    assert report['conditions']['grouped_control']['boundary_bootstrap_95_difference_interval'] is None
    assert report['quality_gate']['status'] == 'fail'
    assert report['benefit_gate']['status'] == 'inconclusive'


def test_excluded_cluster_answers_do_not_enter_pairwise_analysis_or_coverage():
    rows = []
    modes = ('individual', 'ranked_context', 'grouped_score_individual_choice',
             'individual_score_grouped_choice', 'ranked_grouped_control')
    for repeat in (0, 1):
        rows.extend(trial('10', mode, repeat, 'stay') for mode in modes)
        for mode in modes:
            excluded = trial('20', mode, repeat, 'leave' if mode != 'individual' else 'stay')
            excluded['status'] = 'excluded'
            rows.append(excluded)

    report = analyze(rows, dataset_for(rows))

    grouped = report['conditions']['grouped_score_individual_choice']
    assert grouped['matched_decisions'] == 4
    assert grouped['selected_choice_disagreement'] == 0
    assert report['trial_coverage']['boundaries'] == 1
    assert report['excluded_trials'] == 10
    assert report['evaluation_coverage_complete'] is True


def test_passing_numeric_quality_still_requires_separate_perspective_review():
    rows = []
    modes = ('individual', 'ranked_context', 'grouped_score_individual_choice',
             'individual_score_grouped_choice', 'ranked_grouped_control')
    for boundary in range(30):
        for repeat in (0, 1):
            for mode in modes:
                row = trial(str(boundary), mode, repeat, 'stay')
                row['run_id'] = f'run-{boundary % 3}'
                row.pop('perspective_case_ids_reviewed', None)
                rows.append(row)

    report = analyze(rows, dataset_for(rows), seed=3)

    assert report['quality_gate']['status'] == 'pass'
    assert report['perspective_review']['status'] == 'required'
    assert report['perspective_review']['cases'] == [
        'knowledge-swapped', 'owner-knows-closure', 'third-person-conflict']
    assert report['adoption_gate']['status'] == 'blocked'
    assert 'human perspective review' in report['recommendation'].lower()
    assert 'human review required' in render_report(report).lower()


def test_report_command_writes_machine_and_human_readable_outputs(tmp_path):
    trials_path = tmp_path / 'trials.jsonl'
    dataset_path = tmp_path / 'dataset.json'
    output_dir = tmp_path / 'report'
    trials_path.write_text('\n'.join(json.dumps(item) for item in paired_trials()) + '\n', encoding='utf-8')
    dataset_path.write_text(json.dumps({'source_counts': {'boundaries': 2}}), encoding='utf-8')

    call_command('report_jev_batching', trials=str(trials_path), dataset=str(dataset_path),
                 output_dir=str(output_dir), seed=3)

    report = json.loads((output_dir / 'report.json').read_text(encoding='utf-8'))
    markdown = (output_dir / 'report.md').read_text(encoding='utf-8')
    assert report['trial_count'] == len(paired_trials())
    assert report['trial_coverage']['boundaries'] == 2
    assert 'Quality gate' in markdown
    assert 'estimated cost' in markdown.lower()
