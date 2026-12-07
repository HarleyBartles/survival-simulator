"""Measure Jev decision throughput over complete frozen decision boundaries."""

import json
import math
import random
import threading
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from simulation.batching_eval.analysis import (analyze_boundary_efficiency,
    render_boundary_efficiency_report)
from simulation.batching_eval.boundary_runner import POLICIES, plan_boundary_policies, run_boundary_trial
from simulation.batching_eval.dataset import group_boundary
from simulation.batching_eval.runner import estimate_cost
from simulation.jev import JevClient
from simulation.management.commands.evaluate_jev_batching import _has_current_decision_contract
from simulation.worker import MAX_PROVIDER_CONCURRENCY


def tracked_trial_cost(trial, input_price, output_price):
    """Prefer complete provider usage; otherwise retain the request-byte estimate."""
    estimated, _, _ = estimate_cost(
        [len(json.dumps(body, ensure_ascii=False).encode('utf-8'))
         for body in trial['payloads']], input_price, output_price)
    if trial['usage_complete'] and len(trial['usage_records']) == len(trial['attempts']):
        actual = ((trial['usage']['input_tokens'] * input_price
                   + trial['usage']['output_tokens'] * output_price) / 1_000_000)
        return actual, 'provider_reported_token_usage', estimated
    return estimated, 'serialized_request_bytes', estimated


class Command(BaseCommand):
    help = 'Dry-run by default; compare complete frozen boundaries without modifying simulation runs.'

    def add_arguments(self, parser):
        parser.add_argument('--dataset', required=True)
        parser.add_argument('--output-dir', required=True)
        parser.add_argument('--route', choices=('typesafe', 'openrouter'), default='typesafe')
        parser.add_argument('--model', required=True)
        parser.add_argument('--model-release-date',
                            help='Model release date returned by the current authenticated model-list preflight.')
        parser.add_argument('--pricing-source', help='URL or source identifier for explicit token prices.')
        parser.add_argument('--seed', type=int, default=1)
        parser.add_argument('--max-boundaries', type=int)
        parser.add_argument('--group-size', type=int, default=5)
        parser.add_argument('--repeats', type=int, default=2)
        parser.add_argument('--provider-call-cap', type=int)
        parser.add_argument('--estimated-cost-ceiling-usd', type=float,
                            help='Stop starting attempts when tracked/estimated cost reaches this value; '
                                 'provider-side spend is not a hard cap.')
        parser.add_argument('--input-price-per-million', type=float)
        parser.add_argument('--output-price-per-million', type=float)
        parser.add_argument('--paid', action='store_true', help='Contact Jev; requires explicit caps and prices.')

    def handle(self, *args, **options):
        source = Path(options['dataset']).expanduser()
        output = Path(options['output_dir']).expanduser()
        if not source.is_file():
            raise CommandError(f'Dataset does not exist: {source}')
        if output.exists():
            raise CommandError(f'Refusing to overwrite existing output: {output}')
        if options['repeats'] < 1 or options['group_size'] < 2:
            raise CommandError('--repeats must be positive and --group-size must be at least two.')
        if options['max_boundaries'] is not None and options['max_boundaries'] < 1:
            raise CommandError('--max-boundaries must be positive.')
        try:
            dataset = json.loads(source.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f'Could not read frozen dataset: {exc}') from exc
        boundaries = dataset.get('boundaries')
        if (dataset.get('schema_version') != 2
                or dataset.get('context_schema') != 'v5-normalized-person-state'
                or not isinstance(boundaries, list)
                or any(not isinstance(boundary, dict) or not isinstance(boundary.get('requests'), list)
                       or any(not _has_current_decision_contract(row) for row in boundary['requests'])
                       for boundary in boundaries)):
            raise CommandError('Unsupported frozen dataset or invalid v5 decision contract.')
        boundaries = [item for item in boundaries if item['requests']
                      and group_boundary(item['requests'], options['group_size'])[0]]
        eligible_groupable_count = len(boundaries)
        if options['max_boundaries'] is not None and len(boundaries) > options['max_boundaries']:
            rng = random.Random(options['seed'])
            by_run = {}
            for boundary in boundaries:
                by_run.setdefault(boundary['run_id'], []).append(boundary)
            selected = []
            for run in sorted(by_run):
                rng.shuffle(by_run[run])
            while len(selected) < options['max_boundaries'] and any(by_run.values()):
                for run in sorted(by_run):
                    if by_run[run] and len(selected) < options['max_boundaries']:
                        selected.append(by_run[run].pop())
            boundaries = sorted(selected, key=lambda item: (item['run_id'], item['moment_sequence']))
        by_key = {f"{item['run_id']}:{item['moment_sequence']}": item for item in boundaries}

        plan, excluded_boundaries = [], []
        for boundary in boundaries:
            key = f"{boundary['run_id']}:{boundary['moment_sequence']}"
            try:
                estimates = plan_boundary_policies(boundary, options['group_size'], model=options['model'])
                repeated_estimates = plan_boundary_policies(boundary, options['group_size'],
                    model=options['model'])
            except (ValueError, RuntimeError) as exc:
                excluded_boundaries.append({'boundary_key': key, 'reason': str(exc)})
                continue
            if estimates != repeated_estimates:
                raise CommandError(f'Boundary dry-run plan was not deterministic for {key}.')
            for repeat in range(options['repeats']):
                for policy in POLICIES:
                    estimate = estimates[policy]
                    plan.append({'boundary_key': f"{boundary['run_id']}:{boundary['moment_sequence']}",
                        'run_id': boundary['run_id'], 'moment_sequence': boundary['moment_sequence'],
                        'repeat': repeat, 'policy': policy, **estimate})
        if not plan:
            raise CommandError('No groupable complete boundaries were found.')
        cap = 0
        cost = None
        price_input, price_output = options['input_price_per_million'], options['output_price_per_million']
        sizes = [size for item in plan for size in item['request_bytes']]
        # Up to three provider attempts for each planned request. request_bytes
        # also includes the whole-group fallback worst case when grouping Choice.
        cap = sum(item['calls'] for item in plan) * 3
        estimated_tokens = sum((size + 2) // 3 for size in sizes)
        if price_input is not None and price_output is not None:
            cost, _, _ = estimate_cost(sizes * 3, price_input, price_output)
        summary = {'schema_version': 1, 'paid': options['paid'], 'route': options['route'],
            'model': options['model'], 'seed': options['seed'], 'group_size': options['group_size'],
            'repeats': options['repeats'], 'dataset_sha256': dataset.get('content_sha256'),
            'boundaries': len({item['boundary_key'] for item in plan}),
            'eligible_groupable_boundaries_in_dataset': eligible_groupable_count,
            'decision_requests': sum(len(by_key[key]['requests'])
                                     for key in {item['boundary_key'] for item in plan}),
            'excluded_boundaries': excluded_boundaries,
            'run_ids': sorted({item['run_id'] for item in plan}),
            'policies': list(POLICIES), 'provider_call_upper_bound_including_retries_and_fallback': cap,
            'estimated_input_tokens': estimated_tokens * 3,
            'estimated_cost_usd': cost,
            'estimated_cost_ceiling_usd': options['estimated_cost_ceiling_usd'],
            'input_price_per_million_tokens': price_input,
            'output_price_per_million_tokens': price_output,
            'pricing_source': ('https://typesafe.ai/pricing' if options['route'] == 'typesafe'
                               else options['pricing_source']),
            'model_release_date': options['model_release_date'],
            'provider_max_attempts_per_request': 3,
            'cost_estimate_basis': 'UTF-8 request bytes divided by three; output tokens assumed equal to input tokens.',
            'spend_guard_semantics': ('Estimate-based guard, not a hard provider-side spend cap. '
                'Reported usage replaces the estimate after each complete boundary; concurrent calls '
                'already in flight and one boundary may exceed the estimate.'),
            'execution_concurrency': MAX_PROVIDER_CONCURRENCY,
            'deterministic_plan_check': True, 'trials': plan}
        summary['sample_meets_minimum'] = (summary['boundaries'] >= 30 and len(summary['run_ids']) >= 3)

        if options['paid']:
            if not summary['sample_meets_minimum']:
                raise CommandError('Paid mode requires at least 30 plannable boundaries across three runs.')
            missing = [name for name in ('provider_call_cap', 'estimated_cost_ceiling_usd',
                'input_price_per_million', 'output_price_per_million') if options[name] is None]
            if options['route'] == 'typesafe' and not options['model_release_date']:
                missing.append('current model-list release date')
            if options['route'] == 'openrouter' and not options['pricing_source']:
                missing.append('pricing source')
            if missing:
                raise CommandError('Paid mode requires call cap, cost ceiling and explicit input/output prices.')
            if (options['provider_call_cap'] < 1 or not math.isfinite(options['estimated_cost_ceiling_usd'])
                    or options['estimated_cost_ceiling_usd'] <= 0
                    or any(not math.isfinite(value) or value < 0 for value in (price_input, price_output))):
                raise CommandError('Paid caps and prices must be finite and nonnegative.')
            if cap > options['provider_call_cap']:
                raise CommandError(f'Worst case requires {cap} provider attempts, above the call cap; no requests sent.')
            if cost is None or cost > options['estimated_cost_ceiling_usd']:
                raise CommandError(f'Worst-case estimate ${cost} exceeds the ceiling or has no price; no requests sent.')
            rng = random.Random(options['seed'])
            rng.shuffle(plan)
            summary['trials'] = plan

        scratch_root = Path(r'Z:\_agent-scratch\survival-simulator').resolve()
        resolved_output = output.resolve()
        if scratch_root not in resolved_output.parents:
            raise CommandError(f'Output must be a new directory under {scratch_root}.')
        output.mkdir(parents=True, exist_ok=False)
        (output / 'plan.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n',
                                          encoding='utf-8')
        if not options['paid']:
            self.stdout.write(self.style.SUCCESS(
                f"Dry run: {len(plan)} boundary trials, up to {cap} provider attempts, "
                f"estimated cost={cost if cost is not None else 'unknown'}; no Jev requests sent."))
            return

        client = JevClient(route=options['route'], model=options['model'])
        attempts = 0
        spend = 0.0
        lock = threading.Lock()
        trial_path = output / 'trials.jsonl'
        trials = []
        for item in plan:
            boundary = by_key[item['boundary_key']]
            def guard(body):
                nonlocal attempts, spend
                size = len(json.dumps(body, ensure_ascii=False).encode('utf-8'))
                per_call, _, _ = estimate_cost([size], price_input, price_output)
                with lock:
                    if attempts >= options['provider_call_cap']:
                        raise RuntimeError('Provider attempt cap reached.')
                    if spend + per_call > options['estimated_cost_ceiling_usd']:
                        raise RuntimeError('Estimated spend guard reached.')
                    attempts += 1
                    spend += per_call
            # The traced transport enforces the cap at each actual retry, not only per logical call.
            original_transport = client.transport
            def guarded_transport(endpoint, body, headers, timeout):
                guard(body)
                return original_transport(endpoint, body, headers, timeout)
            client.transport = guarded_transport
            trial = run_boundary_trial(boundary, item['policy'], client,
                group_size=options['group_size'], concurrency=MAX_PROVIDER_CONCURRENCY)
            client.transport = original_transport
            trial.update({'repeat': item['repeat'], 'group_size': options['group_size']})
            (trial['estimated_cost_usd'], trial['estimated_cost_source'],
             trial_estimate) = tracked_trial_cost(trial, price_input, price_output)
            with lock:
                spend += trial['estimated_cost_usd'] - trial_estimate
            trials.append(trial)
            with trial_path.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(trial, ensure_ascii=False) + '\n')
            if trial['status'] != 'complete':
                break
        report = analyze_boundary_efficiency(trials)
        (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        (output / 'report.md').write_text(render_boundary_efficiency_report(report), encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(
            f'Boundary evaluation stopped after {attempts} provider attempts; '
            f'tracked spend estimate ${spend:.6f}. Results: {output}'))
