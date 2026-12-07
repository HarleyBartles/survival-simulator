"""Paired, boundary-clustered analysis for offline Jev batching trials."""

import random
import statistics
import math


COMPARE_MODES = ('ranked_context', 'grouped_control', 'ranked_grouped_control',
                 'grouped_shared', 'ranked_grouped_shared')
QUALITY_MODES = ('grouped_control', 'ranked_grouped_control', 'grouped_shared',
                 'ranked_grouped_shared')
BASELINE_MODE = {'ranked_context': 'individual', 'grouped_control': 'individual',
                 'ranked_grouped_control': 'ranked_context', 'grouped_shared': 'individual',
                 'ranked_grouped_shared': 'ranked_context'}


def _models(trial):
    values = {item.get('model') for item in trial.get('usage', []) if item.get('model')}
    values.update(response.get('payload', {}).get('model') for response in trial.get('responses', [])
                  if response.get('payload', {}).get('model'))
    return tuple(sorted(values))


def _distribution(answer):
    probabilities = answer.get('probabilities')
    if not isinstance(probabilities, dict) or not probabilities:
        return None
    if not all(isinstance(value, (int, float)) and math.isfinite(value) and 0 <= value <= 1
               for value in probabilities.values()):
        return None
    if abs(sum(probabilities.values()) - 1) > 0.01:
        return None
    return probabilities


def _context_rating(answer, mode):
    if mode == 'ranked_context':
        evidence = answer.get('evidence') or {}
        return evidence.get('context_rating') or {}, set(evidence.get('selected_candidate_ids') or ())
    rating = answer.get('context_rating') or {}
    selected = {item.get('id') for item in rating.get('choice_context', {}).get('selected_context', [])
                if isinstance(item, dict) and item.get('id')}
    return rating, selected


def _bootstrap_interval(values, seed, repetitions=1000):
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    means = []
    for _ in range(repetitions):
        sample = [rng.choice(values) for _ in values]
        means.append(sum(sample) / len(sample))
    means.sort()
    return [means[int((repetitions - 1) * 0.025)], means[int((repetitions - 1) * 0.975)]]


def analyze(trials, dataset, seed=1):
    trial_rows = list(trials)
    sampled_boundaries = {item.get('boundary_key') or f"{item.get('run_id')}:{item.get('moment_sequence')}"
                          for item in trial_rows}
    sampled_boundaries.discard('None:None')
    sampled_decisions = {(trial.get('boundary_key') or f"{trial.get('run_id')}:{trial.get('moment_sequence')}",
                          answer['request_id'])
                         for trial in trial_rows for answer in trial.get('answers', [])
                         if answer.get('request_id')}
    by_trial = {(item.get('unit_id'), item.get('mode'), item.get('repeat')): item for item in trial_rows}
    answers = {}
    invalid_answers = 0
    for trial in trial_rows:
        for answer in trial.get('answers', []):
            distribution = _distribution(answer)
            if not answer.get('option_id') or distribution is None:
                invalid_answers += 1
                continue
            key = (trial.get('unit_id'), answer['request_id'], trial.get('repeat'), trial['mode'])
            rating, selected = _context_rating(answer, trial['mode'])
            answers[key] = {'option_id': answer['option_id'], 'probabilities': distribution,
                            'trial': trial, 'rating': rating, 'selected_candidate_ids': selected}

    failures = [item for item in trial_rows if item.get('status') != 'complete']
    report_modes = {}
    unmatched_option_pairs = unmatched_model_pairs = 0
    baseline_repeat_by_unit = {}
    baseline_repeat_by_boundary = {}
    baseline_repeat_by_mode = {}
    for baseline_mode in ('individual', 'ranked_context'):
        baseline_keys = sorted(key for key in answers if key[3] == baseline_mode)
        by_request_repeats = {}
        for unit_id, request_id, repeat, _ in baseline_keys:
            by_request_repeats.setdefault((unit_id, request_id), []).append(answers[
                (unit_id, request_id, repeat, baseline_mode)])
        for (unit_id, request_id), values in by_request_repeats.items():
            differences = []
            for left_index in range(len(values)):
                for right_index in range(left_index + 1, len(values)):
                    left, right = values[left_index], values[right_index]
                    if set(left['probabilities']) != set(right['probabilities']):
                        unmatched_option_pairs += 1
                        continue
                    differences.append(float(left['option_id'] != right['option_id']))
            if differences:
                unit_rate = sum(differences) / len(differences)
                unit_trial = values[0]['trial']
                boundary = unit_trial.get('boundary_key', unit_id)
                baseline_repeat_by_unit[(baseline_mode, unit_id, request_id)] = unit_rate
                baseline_repeat_by_boundary.setdefault((baseline_mode, boundary), []).append(unit_rate)
        values = [rate for (mode_key, _, _), rate in baseline_repeat_by_unit.items()
                  if mode_key == baseline_mode]
        baseline_repeat_by_mode[baseline_mode] = sum(values) / len(values) if values else None
    baseline_repeat = baseline_repeat_by_mode['individual']

    for mode in COMPARE_MODES:
        baseline_mode = BASELINE_MODE[mode]
        pairs = []
        for key, candidate in answers.items():
            unit_id, request_id, repeat, candidate_mode = key
            if candidate_mode != mode:
                continue
            baseline = answers.get((unit_id, request_id, repeat, baseline_mode))
            if baseline is None:
                continue
            if set(baseline['probabilities']) != set(candidate['probabilities']):
                unmatched_option_pairs += 1
                continue
            baseline_models, candidate_models = _models(baseline['trial']), _models(candidate['trial'])
            if not baseline_models or not candidate_models or baseline_models != candidate_models:
                unmatched_model_pairs += 1
                continue
            option_ids = sorted(baseline['probabilities'])
            tvd = 0.5 * sum(abs(baseline['probabilities'][option]
                                 - candidate['probabilities'][option]) for option in option_ids)
            pairs.append({'unit_id': unit_id, 'request_id': request_id, 'repeat': repeat,
                          'boundary_key': candidate['trial'].get('boundary_key', unit_id),
                          'disagreement': float(baseline['option_id'] != candidate['option_id']),
                          'tvd': tvd, 'baseline_trial': baseline['trial'],
                          'candidate_trial': candidate['trial']})

        by_boundary = {}
        for pair in pairs:
            by_boundary.setdefault(pair['boundary_key'], []).append(pair['disagreement'])
        condition_by_boundary = {key: sum(values) / len(values) for key, values in by_boundary.items()}
        deltas = []
        for boundary, value in condition_by_boundary.items():
            baseline_values = baseline_repeat_by_boundary.get((baseline_mode, boundary), [])
            if baseline_values:
                deltas.append(value - sum(baseline_values) / len(baseline_values))
        interval = _bootstrap_interval(deltas, seed + COMPARE_MODES.index(mode))
        condition_disagreement = (sum(pair['disagreement'] for pair in pairs) / len(pairs)
                                  if pairs else None)
        tvds = [pair['tvd'] for pair in pairs]
        candidate_trials = {id(pair['candidate_trial']): pair['candidate_trial'] for pair in pairs}.values()
        baseline_trials = {id(pair['baseline_trial']): pair['baseline_trial'] for pair in pairs}.values()
        wall_differences = []
        wall_reductions = []
        wall_by_boundary = {}
        for candidate_trial in candidate_trials:
            baseline_trial = by_trial.get((candidate_trial.get('unit_id'), baseline_mode,
                                           candidate_trial.get('repeat')))
            if baseline_trial and isinstance(candidate_trial.get('elapsed_seconds'), (int, float)):
                difference = (candidate_trial.get('elapsed_seconds', 0)
                              - baseline_trial.get('elapsed_seconds', 0))
                wall_differences.append(difference)
                baseline_elapsed = baseline_trial.get('elapsed_seconds', 0)
                if baseline_elapsed > 0:
                    reduction = 1 - candidate_trial.get('elapsed_seconds', 0) / baseline_elapsed
                    wall_reductions.append(reduction)
                    wall_by_boundary.setdefault(candidate_trial.get('boundary_key',
                        candidate_trial.get('unit_id')), []).append(reduction)
        wall_boundary_means = [sum(values) / len(values) for values in wall_by_boundary.values()]
        costs = [item.get('estimated_cost_usd') for item in candidate_trials]
        cost_complete = bool(costs) and all(isinstance(value, (int, float)) for value in costs)
        baseline_costs = [item.get('estimated_cost_usd') for item in baseline_trials]
        baseline_cost_complete = bool(baseline_costs) and all(
            isinstance(value, (int, float)) for value in baseline_costs)
        cost_reduction = None
        if cost_complete and baseline_cost_complete:
            cost_reduction = 1 - (sum(costs) / max(sum(baseline_costs), 1e-12))
        report_modes[mode] = {
            'matched_decisions': len(pairs),
            'selected_choice_disagreement': condition_disagreement,
            'baseline_mode': baseline_mode,
            'baseline_repeat_disagreement': baseline_repeat_by_mode[baseline_mode],
            'difference_from_baseline_repeat': (condition_disagreement - baseline_repeat_by_mode[baseline_mode]
                if condition_disagreement is not None and baseline_repeat_by_mode[baseline_mode] is not None
                else None),
            'boundary_bootstrap_95_difference_interval': interval,
            'total_variation_median': statistics.median(tvds) if tvds else None,
            'total_variation_values': tvds,
            'paired_wall_time_difference_seconds': wall_differences,
            'paired_wall_time_reduction': wall_reductions,
            'wall_time_reduction_boundary_bootstrap_95_interval': _bootstrap_interval(
                wall_boundary_means, seed + COMPARE_MODES.index(mode)),
            'estimated_cost_usd': sum(costs) if cost_complete else None,
            'estimated_cost_reduction_vs_baseline': cost_reduction,
            'estimated_cost_reduction_vs_individual': cost_reduction,
            'actual_provider_cost_available': False,
        }

    score_context_diagnostics = {}
    for mode in ('ranked_grouped_control', 'ranked_grouped_shared'):
        score_differences, top_overlaps, correlations, candidate_counts = [], [], [], []
        for key, grouped in answers.items():
            unit_id, request_id, repeat, candidate_mode = key
            if candidate_mode != mode:
                continue
            individual = answers.get((unit_id, request_id, repeat, 'ranked_context'))
            if individual is None:
                continue
            individual_scores = {item['candidate_id']: item['score']
                                 for item in individual['rating'].get('scores', [])}
            grouped_scores = {item['candidate_id']: item['score']
                              for item in grouped['rating'].get('scores', [])}
            common_ids = sorted(set(individual_scores) & set(grouped_scores))
            if len(common_ids) < 2:
                continue
            left = [individual_scores[item] for item in common_ids]
            right = [grouped_scores[item] for item in common_ids]
            left_mean, right_mean = sum(left) / len(left), sum(right) / len(right)
            left_variance = sum((value - left_mean) ** 2 for value in left)
            right_variance = sum((value - right_mean) ** 2 for value in right)
            if left_variance and right_variance:
                correlations.append(sum((a - left_mean) * (b - right_mean)
                                        for a, b in zip(left, right))
                                    / math.sqrt(left_variance * right_variance))
            left_top = individual['selected_candidate_ids']
            right_top = grouped['selected_candidate_ids']
            if left_top and right_top:
                top_overlaps.append(len(left_top & right_top) / len(left_top | right_top))
            score_differences.append(sum(abs(a - b) for a, b in zip(left, right)) / len(common_ids))
            candidate_counts.append(len(common_ids))
        score_context_diagnostics[mode] = {
            'paired_person_decisions': len(score_differences),
            'common_candidates_median': statistics.median(candidate_counts) if candidate_counts else None,
            'candidate_score_mean_absolute_difference': (statistics.mean(score_differences)
                                                        if score_differences else None),
            'candidate_score_correlation_median': statistics.median(correlations) if correlations else None,
            'selected_top20_jaccard_mean': statistics.mean(top_overlaps) if top_overlaps else None,
        }

    perspective_reviewed = any(item.get('perspective_cases_reviewed') for item in trial_rows)
    if failures or invalid_answers:
        quality_status = 'fail'
    elif not any(report_modes[mode]['matched_decisions'] for mode in QUALITY_MODES):
        quality_status = 'inconclusive'
    elif any(report_modes[mode]['boundary_bootstrap_95_difference_interval']
             and report_modes[mode]['boundary_bootstrap_95_difference_interval'][0] > 0.05
             for mode in QUALITY_MODES):
        quality_status = 'fail'
    elif not perspective_reviewed:
        quality_status = 'inconclusive'
    elif any(report_modes[mode]['matched_decisions'] == 0 for mode in QUALITY_MODES):
        quality_status = 'inconclusive'
    elif all(item['boundary_bootstrap_95_difference_interval']
             and item['boundary_bootstrap_95_difference_interval'][1] <= 0.05
             for item in (report_modes[mode] for mode in QUALITY_MODES)
             if item['matched_decisions']):
        quality_status = 'pass'
    else:
        quality_status = 'inconclusive'

    if quality_status != 'pass':
        benefit_status = 'inconclusive'
    else:
        time_wins = any(item['wall_time_reduction_boundary_bootstrap_95_interval']
                        and item['wall_time_reduction_boundary_bootstrap_95_interval'][0] >= 0.2
                        for item in report_modes.values())
        benefit_status = 'pass' if time_wins else 'inconclusive'

    if quality_status == 'fail':
        recommendation = 'Keep individual calls; the quality gate failed.'
    elif quality_status != 'pass':
        recommendation = 'Keep individual calls; evidence is inconclusive.'
    elif benefit_status == 'pass':
        recommendation = 'Consider a bounded grouped-call follow-up; do not enable batching from this report alone.'
    else:
        recommendation = 'Keep individual calls; no verified material benefit was demonstrated.'
    return {'schema_version': 1, 'seed': seed,
            'dataset_coverage': dataset.get('source_counts', {}),
            'trial_coverage': {'boundaries': len(sampled_boundaries), 'decisions': len(sampled_decisions)},
            'trial_count': len(trial_rows), 'failed_trials': len(failures),
            'invalid_answers': invalid_answers,
            'exclusions': {'unmatched_option_pairs': unmatched_option_pairs,
                           'unmatched_model_pairs': unmatched_model_pairs},
            'baseline_repeat_disagreement': baseline_repeat,
            'score_context_diagnostics': score_context_diagnostics,
            'perspective_cases_reviewed': perspective_reviewed,
            'quality_gate': {'status': quality_status,
                             'choice_disagreement_limit_above_baseline': 0.05,
                             'perspective_review_required': True,
                             'compared_modes': list(QUALITY_MODES)},
            'benefit_gate': {'status': benefit_status,
                             'time_reduction_target': 0.2,
                             'cost_reduction_target': 0.2,
                             'actual_cost_required_for_cost_gate': True},
            'conditions': report_modes, 'recommendation': recommendation}


def render_report(report):
    lines = ['# Jev context ranking and batching evaluation', '',
             f"Trials: {report['trial_count']}; sampled coverage: {report['trial_coverage']}; "
             f"source dataset: {report['dataset_coverage']}",
             f"Quality gate: **{report['quality_gate']['status']}**",
             f"Benefit gate: **{report['benefit_gate']['status']}**", '',
             '| Condition | Paired decisions | Choice disagreement | Baseline repeat disagreement | Median TVD | Estimated cost reduction vs paired baseline |',
             '| --- | ---: | ---: | ---: | ---: | ---: |']
    for mode, values in report['conditions'].items():
        fmt = lambda value: 'unknown' if value is None else f'{value:.3f}'
        lines.append(f"| {mode} | {values['matched_decisions']} | "
                     f"{fmt(values['selected_choice_disagreement'])} | "
                     f"{fmt(values['baseline_repeat_disagreement'])} | "
                     f"{fmt(values['total_variation_median'])} | "
                     f"{fmt(values['estimated_cost_reduction_vs_baseline'])} |")
    lines.extend(['', '## Grouped score context drift', '',
                  '| Condition | Paired person decisions | Common candidates (median) | Mean score difference | Median score correlation | Mean top-20 Jaccard |',
                  '| --- | ---: | ---: | ---: | ---: | ---: |'])
    for mode, values in report['score_context_diagnostics'].items():
        fmt = lambda value: 'unknown' if value is None else f'{value:.3f}'
        lines.append(f"| {mode} | {values['paired_person_decisions']} | "
                     f"{fmt(values['common_candidates_median'])} | "
                     f"{fmt(values['candidate_score_mean_absolute_difference'])} | "
                     f"{fmt(values['candidate_score_correlation_median'])} | "
                     f"{fmt(values['selected_top20_jaccard_mean'])} |")
    lines.extend(['', '## Exclusions', '',
                  f"Mismatched offered-option pairs: {report['exclusions']['unmatched_option_pairs']}",
                  f"Mismatched or unknown model pairs: {report['exclusions']['unmatched_model_pairs']}",
                  f"Perspective cases reviewed: {report['perspective_cases_reviewed']}", '',
                  'The ranked individual condition measures context-funnel drift against the prior full-context call. '
                  'The batching quality gate compares each grouped condition with its matching individual baseline '
                  '(ranked to ranked, unranked to unranked).', '',
                  "Grouped score diagnostics compare score levels and selected top-20 facts with the same person's "
                  'ranked individual condition. They describe score-context drift but cannot identify whether a '
                  'choice change came from grouped scoring or grouped choice without a further ablation.', '',
                  '## Recommendation', '', report['recommendation'], '',
                  'Provider-cost values are estimates from reported token usage and supplied prices. '
                  'They are not invoice totals. Grouped input is shared with Jev and does not provide technical '
                  'privacy isolation. Absence of an observed perspective leak is not proof of isolation.', ''])
    return '\n'.join(lines)
