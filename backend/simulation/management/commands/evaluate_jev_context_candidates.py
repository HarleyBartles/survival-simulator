"""Dry-run compact Jev context candidate arms on frozen v5 boundaries."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from simulation.batching_eval.context_candidate_eval import plan_context_candidate_boundaries
from .evaluate_jev_batching import _has_current_decision_contract


class Command(BaseCommand):
    help = 'Build a no-network candidate packet and cost comparison from a frozen v5 dataset.'

    def add_arguments(self, parser):
        parser.add_argument('--dataset', required=True)
        parser.add_argument('--output-dir', required=True)
        parser.add_argument('--model', default='jev-latest')
        parser.add_argument('--max-boundaries', type=int, default=30)
        parser.add_argument('--repeats', type=int, default=2)
        parser.add_argument('--recent-history', type=int, default=5)
        parser.add_argument('--seed', type=int, default=1)
        parser.add_argument('--request-byte-limit', type=int, default=76_800)
        parser.add_argument('--max-score-packets', type=int, default=8)
        parser.add_argument('--input-price-per-million', type=float, required=True)
        parser.add_argument('--output-price-per-million', type=float, required=True)
        parser.add_argument('--pricing-source', required=True)

    def handle(self, *args, **options):
        source = Path(options['dataset']).expanduser()
        output = Path(options['output_dir']).expanduser()
        if not source.is_file():
            raise CommandError(f'Dataset does not exist: {source}')
        if output.exists():
            raise CommandError(f'Refusing to overwrite existing output: {output}')
        try:
            dataset = json.loads(source.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError) as exc:
            raise CommandError(f'Could not read frozen dataset: {exc}') from exc
        if (dataset.get('schema_version') != 2
                or dataset.get('context_schema') != 'v5-normalized-person-state'
                or not isinstance(dataset.get('boundaries'), list)):
            raise CommandError('Candidate evaluation requires the frozen v5 boundary dataset.')
        for boundary in dataset['boundaries']:
            if (not isinstance(boundary, dict) or not isinstance(boundary.get('run_id'), str)
                    or not isinstance(boundary.get('moment_sequence'), int)
                    or not isinstance(boundary.get('requests'), list)):
                raise CommandError('Frozen dataset contains a malformed decision boundary.')
            for row in boundary['requests']:
                if not _has_current_decision_contract(row):
                    raise CommandError('Frozen dataset contains a request outside the v5 Jev contract.')
        try:
            plan = plan_context_candidate_boundaries(dataset,
                repeats=options['repeats'], recent_history=options['recent_history'],
                max_boundaries=options['max_boundaries'], seed=options['seed'],
                request_byte_limit=options['request_byte_limit'],
                max_score_packets=options['max_score_packets'], model=options['model'],
                input_price_per_million=options['input_price_per_million'],
                output_price_per_million=options['output_price_per_million'])
        except (TypeError, ValueError) as exc:
            raise CommandError(f'Could not plan candidate packets: {exc}') from exc
        plan['pricing_source'] = options['pricing_source']
        plan['dataset_source'] = str(source.resolve())
        scratch_root = Path(r'Z:\_agent-scratch\survival-simulator').resolve()
        resolved_output = output.resolve()
        if scratch_root not in resolved_output.parents:
            raise CommandError(f'Output must be a new directory under {scratch_root}.')
        output.mkdir(parents=True, exist_ok=False)
        (output / 'plan.json').write_text(json.dumps(plan, ensure_ascii=False, indent=2) + '\n',
                                          encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(
            f"Dry run: {plan['boundaries']} boundaries across {len(plan['run_ids'])} runs; "
            f"no Jev requests sent. Plan: {output / 'plan.json'}"))
