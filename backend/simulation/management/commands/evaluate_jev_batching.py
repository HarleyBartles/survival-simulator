import json
import math
import random
import threading
import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from simulation.batching_eval.packets import PacketTooLarge, build_packets
from simulation.batching_eval.dataset import group_boundary
from simulation.batching_eval.runner import (
    MODES, EvaluationBudgetExceeded, estimate_cost, evaluation_units, plan_trial, run_trial, unit_modes,
)
from simulation.domain.v5.person_state import CONTEXT_SEMANTICS_VERSION, DECISION_CONTEXT_MODE, SIMULATION_VERSION
from simulation.jev import JevClient


def _has_current_decision_contract(row):
    if not isinstance(row, dict):
        return False
    for key in ('request', 'ranked_request'):
        request = row.get(key)
        if not isinstance(request, dict):
            return False
        context = request.get('context')
        contract = context.get('decision_contract') if isinstance(context, dict) else None
        if (request.get('simulation_version') != SIMULATION_VERSION
                or request.get('context_semantics_version') != CONTEXT_SEMANTICS_VERSION
                or request.get('decision_context_mode') != DECISION_CONTEXT_MODE
                or not isinstance(contract, dict)
                or contract.get('id') != CONTEXT_SEMANTICS_VERSION
                or contract.get('simulation_version') != SIMULATION_VERSION
                or not isinstance(request.get('options'), list) or not request['options']):
            return False
    request, ranked = row['request'], row['ranked_request']
    return (request.get('id') == row.get('request_id') == ranked.get('id')
            and request.get('person_id') == row.get('person_id') == ranked.get('person_id')
            and request.get('context') == ranked.get('context')
            and request.get('options') == ranked.get('options'))


class Command(BaseCommand):
    help = ('Dry-run by default. With --paid, compare only frozen recorded decision packets and write '
            'sanitized payload, response, usage and timing evidence. This command never modifies simulation runs.')

    def add_arguments(self, parser):
        parser.add_argument('--dataset', required=True, help='Frozen JSON from export_batching_dataset.')
        parser.add_argument('--output-dir', required=True, help='New output directory outside repository test fixtures.')
        parser.add_argument('--route', choices=('typesafe', 'openrouter'), default='openrouter')
        parser.add_argument('--model', required=True, help='Explicit Jev model ID for every trial.')
        parser.add_argument('--seed', type=int, default=1)
        parser.add_argument('--max-boundaries', type=int,
                            help='Seeded sample of complete boundaries to plan or evaluate.')
        parser.add_argument('--group-size', action='append', type=int, default=[])
        parser.add_argument('--factorial-ablation', action='store_true',
                            help='Use one seeded matched event group per groupable boundary; omit unmatched singles.')
        parser.add_argument('--repeats', type=int, default=2)
        parser.add_argument('--provider-call-cap', type=int)
        parser.add_argument('--cost-ceiling-usd', type=float)
        parser.add_argument('--input-price-per-million', type=float)
        parser.add_argument('--output-price-per-million', type=float)
        parser.add_argument('--paid', action='store_true', help='Contact Jev; requires explicit call and spend caps.')

    def handle(self, *args, **options):
        dataset_path = Path(options['dataset']).expanduser()
        output_dir = Path(options['output_dir']).expanduser()
        if not dataset_path.is_file():
            raise CommandError(f'Dataset does not exist: {dataset_path}')
        if output_dir.exists():
            raise CommandError(f'Refusing to overwrite existing evaluation directory: {output_dir}')
        if options['repeats'] < 1:
            raise CommandError('--repeats must be at least 1')
        if options['max_boundaries'] is not None and options['max_boundaries'] < 1:
            raise CommandError('--max-boundaries must be at least 1')
        group_sizes = options['group_size'] or [5]
        if any(size < 2 for size in group_sizes):
            raise CommandError('--group-size values must be at least 2')
        try:
            dataset = json.loads(dataset_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as error:
            raise CommandError(f'Could not read frozen dataset: {error}') from error
        if (dataset.get('schema_version') != 2
                or dataset.get('context_schema') != 'v5-normalized-person-state'
                or not isinstance(dataset.get('boundaries'), list)
                or any(not isinstance(boundary, dict)
                       or not isinstance(boundary.get('requests'), list)
                       or any(not _has_current_decision_contract(row)
                              for row in boundary['requests'])
                       for boundary in dataset['boundaries'])):
            if (dataset.get('context_schema') == 'v5-normalized-person-state'
                    and isinstance(dataset.get('boundaries'), list)):
                raise CommandError('Invalid v5 decision contract in frozen dataset')
            raise CommandError('Unsupported frozen dataset schema')

        rng = random.Random(options['seed'])
        original_boundaries = dataset['boundaries']
        factorial_boundaries = [boundary for boundary in original_boundaries
                                if group_boundary(boundary['requests'], max_size=max(group_sizes))[0]]
        sampling_pool = factorial_boundaries if options['factorial_ablation'] else original_boundaries
        if options['max_boundaries'] is not None and len(sampling_pool) > options['max_boundaries']:
            by_run = {}
            for index, boundary in enumerate(sampling_pool):
                by_run.setdefault(boundary['run_id'], []).append((index, boundary))
            for rows in by_run.values():
                rng.shuffle(rows)
            selected = []
            while len(selected) < options['max_boundaries']:
                added = False
                for run_id in sorted(by_run):
                    if by_run[run_id] and len(selected) < options['max_boundaries']:
                        selected.append(by_run[run_id].pop())
                        added = True
                if not added:
                    break
            selected_indexes = sorted(index for index, _ in selected)
            dataset = {**dataset, 'boundaries': [sampling_pool[index] for index in selected_indexes]}
        elif options['factorial_ablation']:
            dataset = {**dataset, 'boundaries': sampling_pool}
        units, grouping_exclusions = evaluation_units(
            dataset, group_sizes, include_unmatched=not options['factorial_ablation'],
            max_groups_per_boundary=1 if options['factorial_ablation'] else None,
            seed=options['seed'])
        plan = []
        packet_plan_cache = {}
        for unit in units:
            for repeat in range(options['repeats']):
                modes = list(unit_modes(unit))
                rng.shuffle(modes)
                for order, mode in enumerate(modes):
                    entry = {'unit_id': unit['unit_id'], 'run_id': unit['run_id'],
                             'moment_sequence': unit['moment_sequence'], 'group_size': unit['group_size'],
                             'event_id': unit.get('event_id'), 'member_request_ids': [
                                 row['request_id'] for row in unit['requests']],
                             'repeat': repeat, 'condition_order': order, 'mode': mode}
                    try:
                        cache_key = (unit['unit_id'], mode, options['model'])
                        if cache_key not in packet_plan_cache:
                            packet_plan_cache[cache_key] = plan_trial(unit, mode, model=options['model'])
                        estimate = packet_plan_cache[cache_key]
                        entry.update(estimate)
                        entry['estimated_input_tokens'] = sum((size + 2) // 3
                                                              for size in estimate['request_bytes'])
                    except (PacketTooLarge, ValueError) as error:
                        entry.update({'calls': None, 'request_bytes': [],
                                      'preflight_error': str(error), 'status': 'excluded'})
                    plan.append(entry)

        all_sizes = [size for entry in plan if entry.get('calls') is not None
                     for size in entry['request_bytes']]
        estimated_usd = None
        if options['input_price_per_million'] is not None:
            estimated_usd, estimated_tokens, estimated_output = estimate_cost(
                all_sizes, options['input_price_per_million'], options['output_price_per_million'] or 0)
        else:
            estimated_tokens, estimated_output = sum((size + 2) // 3 for size in all_sizes), None
        summary = {'schema_version': 1, 'paid': options['paid'], 'provider': options['route'],
                   'model': options['model'], 'seed': options['seed'], 'group_sizes': group_sizes,
                   'repeats': options['repeats'], 'dataset_sha256': dataset.get('content_sha256'),
                   'dataset_source_counts': dataset.get('source_counts'),
                   'available_boundaries': len(original_boundaries),
                   'available_factorial_boundaries': len(factorial_boundaries),
                   'sampled_boundaries': len(dataset['boundaries']),
                   'sampled_run_ids': sorted({item['run_id'] for item in dataset['boundaries']}),
                   'factorial_ablation': options['factorial_ablation'],
                   'sampling_seed': options['seed'],
                   'grouping_exclusions': grouping_exclusions,
                   'planned_trials': len(plan), 'planned_provider_calls': sum(
                       entry.get('calls') or 0 for entry in plan),
                   'estimated_input_tokens': estimated_tokens,
                   'estimated_output_tokens': estimated_output,
                   'estimated_cost_usd': estimated_usd,
                   'cost_estimate_basis': 'UTF-8 request bytes divided by three; output tokens assumed equal to input tokens.'
                       if estimated_usd is not None else 'Cost unknown; supply current explicit prices.',
                   'condition_order': plan}

        if options['paid']:
            required = ('provider_call_cap', 'cost_ceiling_usd', 'input_price_per_million',
                        'output_price_per_million')
            missing = [name for name in required if options[name] is None]
            if missing:
                raise CommandError('Paid mode requires explicit call cap, cost ceiling, and input/output prices.')
            if (options['provider_call_cap'] < 1 or not math.isfinite(options['cost_ceiling_usd'])
                    or options['cost_ceiling_usd'] <= 0
                    or not math.isfinite(options['input_price_per_million'])
                    or not math.isfinite(options['output_price_per_million'])
                    or options['input_price_per_million'] < 0 or options['output_price_per_million'] < 0):
                raise CommandError('Paid-mode call cap must be positive and prices/cost ceiling nonnegative.')
            if summary['planned_provider_calls'] > options['provider_call_cap']:
                raise CommandError(f"Plan needs up to {summary['planned_provider_calls']} provider attempts, "
                                   f"above call cap {options['provider_call_cap']}; no calls were made.")
            if estimated_usd is not None and estimated_usd > options['cost_ceiling_usd']:
                raise CommandError(f"Estimated cost ${estimated_usd:.6f} exceeds ceiling "
                                   f"${options['cost_ceiling_usd']:.6f}; no calls were made.")

        output_dir.mkdir(parents=True, exist_ok=False)
        (output_dir / 'plan.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n',
                                              encoding='utf-8')
        if not options['paid']:
            self.stdout.write(self.style.SUCCESS(
                f"Dry run: {summary['planned_trials']} trials, {summary['planned_provider_calls']} provider calls, "
                f"estimated cost={estimated_usd if estimated_usd is not None else 'unknown'}; no Jev requests sent."))
            return

        client = JevClient(route=options['route'], model=options['model'])
        totals = {'calls': 0, 'estimated_cost_usd': 0.0}
        budget_lock = threading.Lock()
        stop = False
        trials_path = output_dir / 'trials.jsonl'
        with trials_path.open('x', encoding='utf-8') as trial_file:
            for entry in plan:
                if stop:
                    trial_file.write(json.dumps({'trial_id': None, 'unit_id': entry['unit_id'],
                        'run_id': entry['run_id'], 'moment_sequence': entry['moment_sequence'],
                        'mode': entry['mode'], 'repeat': entry['repeat'], 'status': 'not_run',
                        'error': 'Budget guard stopped the study before this scheduled trial.',
                        'provider_calls': 0, 'answers': []}, ensure_ascii=False) + '\n')
                    trial_file.flush()
                    continue
                unit = next((item for item in units if item['unit_id'] == entry['unit_id']), None)
                if entry.get('status') == 'excluded' or unit is None:
                    trial_file.write(json.dumps({'trial_id': None, 'unit_id': entry['unit_id'],
                        'run_id': entry['run_id'], 'moment_sequence': entry['moment_sequence'],
                        'mode': entry['mode'], 'repeat': entry['repeat'], 'status': 'excluded',
                        'error': entry.get('preflight_error', 'No matching scheduled unit.'),
                        'provider_calls': 0, 'answers': []}, ensure_ascii=False) + '\n')
                    trial_file.flush()
                    continue
                def guard(body):
                    size = len(json.dumps(body, ensure_ascii=False).encode('utf-8'))
                    cost, _, _ = estimate_cost([size], options['input_price_per_million'],
                                               options['output_price_per_million'])
                    with budget_lock:
                        if totals['calls'] >= options['provider_call_cap']:
                            raise EvaluationBudgetExceeded('Provider call cap reached')
                        if totals['estimated_cost_usd'] + cost > options['cost_ceiling_usd']:
                            raise EvaluationBudgetExceeded('Estimated cost ceiling reached')
                        totals['calls'] += 1
                        totals['estimated_cost_usd'] += cost

                condition_packets = None
                if entry['mode'] in ('grouped_control', 'grouped_shared'):
                    condition_packets = build_packets(unit, entry['mode'], client.request_byte_limit,
                                                      options['model'])
                trial = run_trial(unit, entry['mode'], condition_packets, client, time.perf_counter, guard)
                trial.update({'unit_id': entry['unit_id'], 'group_size': entry['group_size'],
                              'repeat': entry['repeat'], 'condition_order': entry['condition_order'],
                              'seed': options['seed'],
                              'boundary_key': f"{entry['run_id']}:{entry['moment_sequence']}"})
                trial['trial_id'] = f"{trial['trial_id']}:{entry['unit_id']}:{entry['repeat']}"
                total_input = sum(item.get('usage', {}).get('input_tokens', 0) for item in trial['usage'])
                total_output = sum(item.get('usage', {}).get('output_tokens', 0) for item in trial['usage'])
                complete_usage = (len(trial['responses']) == len(trial['usage'])
                                  and all(isinstance(item.get('usage', {}).get('input_tokens'), int)
                                          and isinstance(item.get('usage', {}).get('output_tokens'), int)
                                          for item in trial['usage']))
                trial['estimated_cost_usd'] = ((total_input * options['input_price_per_million']
                    + total_output * options['output_price_per_million']) / 1_000_000
                    if complete_usage else None)
                trial['reported_token_usage'] = {'input_tokens': total_input, 'output_tokens': total_output}
                trial_file.write(json.dumps(trial, ensure_ascii=False) + '\n')
                trial_file.flush()
                if trial['status'] == 'incomplete':
                    stop = True
        self.stdout.write(self.style.SUCCESS(
            f"Paid trial stopped after {totals['calls']} provider attempts, with ${totals['estimated_cost_usd']:.6f} "
            f"preflight-estimated spend. Results: {trials_path}"))
