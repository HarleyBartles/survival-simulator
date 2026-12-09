"""Compare event-driven, fixed-step and hybrid clocks outside the live worker."""

import hashlib
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from django.core.management.base import BaseCommand, CommandError

from simulation.timing_eval.policies import calm_hotel_choice
from simulation.timing_eval.profiling import profile_scenario
from simulation.timing_eval.runner import (compare_clock_results, run_scenario,
                                           _event_order_signature)
from simulation.timing_eval.scenarios import (DEFAULT_HORIZON_SECONDS, DEFAULT_SEED,
                                              build_calm_hotel_scenario,
                                              build_encounter_scenario)


MODEL_SETTINGS = {
    'event_driven': ('event_driven', None),
    'fixed_1s': ('fixed_step', 1),
    'fixed_5s': ('fixed_step', 5),
    'fixed_10s': ('fixed_step', 10),
    'hybrid_1s': ('hybrid', 1),
}
DEFAULT_MODEL_NAMES = ('event_driven', 'fixed_5s', 'fixed_10s', 'hybrid_1s')


def selected_model_names(requested_models):
    return tuple(requested_models) if requested_models else DEFAULT_MODEL_NAMES


def _event_digest(events):
    payload = json.dumps(_event_order_signature(events), separators=(',', ':'),
                         ensure_ascii=True).encode('utf-8')
    return hashlib.sha256(payload).hexdigest()


def _model_summary(name, repeat, result, reference=None):
    work_deltas = result.get('boundary_work_deltas', [])
    schedule_counts = {'added': 0, 'cancelled': 0, 'rescheduled': 0}
    for delta in work_deltas:
        for change in delta.get('schedule_changes', []):
            operation = change.get('operation')
            if operation in schedule_counts:
                schedule_counts[operation] += 1
    return {
        'model': name,
        'repeat': repeat,
        'state_ownership_mode': result['state_ownership']['mode'],
        'full_world_copy_elisions': result['state_ownership']['full_world_copy_elisions'],
        'clock_model': result['clock_model'],
        'step_seconds': result['step_seconds'],
        'horizon_seconds': result['horizon_seconds'],
        'simulated_seconds': result['simulated_seconds'],
        'boundary_count': result['boundary_count'],
        'stepped_boundary_count': result['stepped_boundary_count'],
        'scripted_choice_count_jev_equivalent': result['decision_count'],
        'event_count': len(result['events']),
        'event_order_sha256': _event_digest(result['events']),
        'decision_request_sha256': hashlib.sha256(
            ''.join(result.get('decision_request_digests', [])).encode('ascii')).hexdigest(),
        'wall_seconds': result['wall_seconds'],
        'next_boundary_total_ms': result['next_boundary_total_ms'],
        'scheduler_scan_metrics': result['scheduler_scan_metrics'],
        'boundary_gap_distribution': result['boundary_gap_distribution'],
        'decision_batch_distribution': result['decision_batch_distribution'],
        'boundary_time_windows': result['boundary_time_windows'],
        'checkpoint_payload_bytes': result['checkpoint_payload_bytes'],
        'event_payload_bytes': result['event_payload_bytes'],
        'max_scheduled_event_lateness_seconds': result['max_event_lateness_seconds'],
        'scheduled_event_lateness_seconds': result['scheduled_event_lateness_seconds'],
        'activity_lateness_seconds': result['activity_lateness_seconds'],
        'other_deadline_lateness_seconds': result['other_deadline_lateness_seconds'],
        'outcomes': result['outcomes'],
        'event_order_comparison': (compare_clock_results(reference, result)
                                   if reference is not None else None),
        'work_queue_summary': result.get('work_queue_summary'),
        'decision_discovery': result.get('decision_discovery'),
        'work_delta_summary': {
            'boundaries': len(work_deltas),
            'person_touches': sum(len(delta.get('touched_people', []))
                                  for delta in work_deltas),
            'decision_wakeups': sum(len(delta.get('decision_wakeups', {}))
                                    for delta in work_deltas),
            'passive_observations': sum(len(delta.get('passive_observations', []))
                                        for delta in work_deltas),
            'schedule_changes': schedule_counts,
            'task_changes': sum(len(delta.get('task_changes', []))
                                for delta in work_deltas),
        },
    }


def _append_jsonl(path, payload):
    with path.open('a', encoding='utf-8') as output:
        output.write(json.dumps(payload, sort_keys=True, separators=(',', ':')) + '\n')
        output.flush()


def _prepare_output_dir(requested, repo_root):
    if requested is None:
        return Path(tempfile.mkdtemp(prefix='survival-simulator-timing-'))
    path = Path(requested).expanduser().resolve()
    try:
        path.relative_to(repo_root)
    except ValueError:
        pass
    else:
        raise CommandError('Benchmark output must be outside the repository checkout')
    try:
        path.mkdir(parents=True, exist_ok=False)
    except FileExistsError as error:
        raise CommandError(f'Output directory already exists: {path}') from error
    return path


class Command(BaseCommand):
    help = 'Run a reproducible clock-model evaluation without Jev or the simulation worker.'

    def add_arguments(self, parser):
        parser.add_argument('--seed', type=int, default=DEFAULT_SEED)
        parser.add_argument('--horizon-seconds', type=int, default=DEFAULT_HORIZON_SECONDS)
        parser.add_argument('--repeats', type=int, default=1)
        parser.add_argument('--output-dir', type=Path)
        parser.add_argument('--model', action='append', choices=sorted(MODEL_SETTINGS),
                            help='Limit calm-hotel runs to selected models; may be repeated.')
        parser.add_argument('--state-ownership', choices=('snapshot', 'owned'), default='snapshot',
                            help='Select the working-state mode for evaluator runs (default: snapshot).')
        parser.add_argument('--decision-discovery', choices=('scan', 'incremental'), default='scan',
                            help='Select full-scan or evaluator-only incremental candidate discovery.')
        parser.add_argument('--profile', action='store_true',
                            help='Profile one event-driven 30-minute run; requires --model event_driven and --repeats 1.')
        parser.add_argument('--compare-queue', action='store_true',
                            help='Rebuild and compare the local work queue at each boundary; requires --model event_driven and --repeats 1.')

    def handle(self, *args, **options):
        seed = options['seed']
        horizon = options['horizon_seconds']
        repeats = options['repeats']
        if horizon <= 0 or repeats <= 0:
            raise CommandError('Horizon and repeats must be positive integers')

        repo_root = Path(__file__).resolve().parents[4]
        output_dir = _prepare_output_dir(options['output_dir'], repo_root)
        results_path = output_dir / 'runs.jsonl'
        comparison_path = output_dir / 'comparisons.jsonl'
        boundary_profiles_path = output_dir / 'boundary_profiles.jsonl'
        models = selected_model_names(options['model'])
        if (options['profile'] or options['compare_queue']) and (models != ('event_driven',) or repeats != 1):
            raise CommandError('--profile and --compare-queue require exactly --model event_driven and --repeats 1')
        if options['profile'] and options['compare_queue']:
            raise CommandError('--profile and --compare-queue must run separately')
        if options['profile'] and options['decision_discovery'] != 'scan':
            raise CommandError('--profile currently profiles only scan-based decision discovery')
        baseline_by_repeat = {}

        for model_name in models:
            clock_model, step_seconds = MODEL_SETTINGS[model_name]
            for repeat in range(1, repeats + 1):
                initial = build_calm_hotel_scenario(seed=seed, horizon_seconds=horizon)
                if options['profile']:
                    result, profile = profile_scenario(
                        initial, clock_model=clock_model, step_seconds=step_seconds,
                        decision_policy=calm_hotel_choice, horizon_seconds=horizon,
                        state_ownership=options['state_ownership'])
                    profile['state_ownership_mode'] = options['state_ownership']
                    (output_dir / 'profile.json').write_text(
                        json.dumps(profile, indent=2, sort_keys=True), encoding='utf-8')
                else:
                    result = run_scenario(initial, clock_model=clock_model,
                                          step_seconds=step_seconds,
                                          decision_policy=calm_hotel_choice,
                                          horizon_seconds=horizon,
                                          queue_diagnostics=options['compare_queue'],
                                          state_ownership=options['state_ownership'],
                                          decision_discovery=options['decision_discovery'])
                reference = baseline_by_repeat.get(repeat)
                summary = _model_summary(model_name, repeat, result, reference)
                _append_jsonl(results_path, summary)
                _append_jsonl(boundary_profiles_path, {
                    'model': model_name, 'repeat': repeat,
                    'boundaries': result['boundary_metrics']})
                if model_name == 'event_driven':
                    baseline_by_repeat[repeat] = result
                self.stdout.write(
                    f"{model_name} repeat {repeat}/{repeats}: "
                    f"{result['boundary_count']} boundaries, {result['decision_count']} choices, "
                    f"{result['wall_seconds']:.2f}s")

        encounter_initial = build_encounter_scenario(seed=seed, horizon_seconds=60)
        encounter_baseline = run_scenario(
            encounter_initial, clock_model='event_driven', step_seconds=None,
            decision_policy=_continue_encounter, horizon_seconds=60,
            state_ownership=options['state_ownership'])
        encounter_models = {'event_driven': (encounter_baseline, None)}
        for step_seconds in (1, 5, 10):
            encounter_models[f'fixed_{step_seconds}s'] = (
                run_scenario(encounter_initial, clock_model='fixed_step',
                             step_seconds=step_seconds, decision_policy=_continue_encounter,
                             horizon_seconds=60, state_ownership=options['state_ownership']),
                encounter_baseline)
            encounter_models[f'hybrid_{step_seconds}s'] = (
                run_scenario(encounter_initial, clock_model='hybrid',
                             step_seconds=step_seconds, decision_policy=_continue_encounter,
                             horizon_seconds=60, state_ownership=options['state_ownership']),
                encounter_baseline)
        for model_name, (result, reference) in encounter_models.items():
            summary = _model_summary(model_name, 1, result, reference)
            summary['scenario'] = 'tight_encounter'
            _append_jsonl(comparison_path, summary)
            _append_jsonl(boundary_profiles_path, {
                'model': model_name, 'scenario': 'tight_encounter',
                'boundaries': result['boundary_metrics']})

        summary = {
            'created_at_utc': datetime.now(timezone.utc).isoformat(),
            'seed': seed,
            'horizon_seconds': horizon,
            'repeats': repeats,
            'models': models,
            'calm_hotel_rows': len(models) * repeats,
            'encounter_rows': len(encounter_models),
            'calm_hotel_median_wall_seconds': {
                model: median(row['wall_seconds'] for row in
                              _read_model_rows(results_path, model))
                for model in models
            },
            'output_files': {'calm_hotel': str(results_path),
                             'encounter': str(comparison_path),
                             'boundary_profiles': str(boundary_profiles_path)},
            'measurement_limits': [
                'Choice counts are scripted Jev-equivalent decisions; no provider calls were made.',
                'Payload sizes measure serialized snapshots and events, not database disk usage.',
                'Results are specific to this seed, horizon, scenario and scripted policy.',
            ],
        }
        (output_dir / 'summary.json').write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(f'Wrote timing evaluation to {output_dir}'))


def _read_model_rows(path, model_name):
    with path.open(encoding='utf-8') as source:
        for line in source:
            row = json.loads(line)
            if row['model'] == model_name:
                yield row


def _continue_encounter(request):
    option_ids = {option['id'] for option in request['options']}
    if 'continue' in option_ids:
        return 'continue'
    if 'hide' in option_ids:
        return 'hide'
    return request['options'][0]['id']
