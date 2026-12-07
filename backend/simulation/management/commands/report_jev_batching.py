import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from simulation.batching_eval.analysis import analyze, render_report


class Command(BaseCommand):
    help = 'Analyze saved offline Jev trials and write JSON and Markdown reports without provider calls.'

    def add_arguments(self, parser):
        parser.add_argument('--trials', required=True, help='JSONL written by evaluate_jev_batching --paid.')
        parser.add_argument('--dataset', required=True, help='Frozen dataset used for those trials.')
        parser.add_argument('--output-dir', required=True, help='New report directory.')
        parser.add_argument('--seed', type=int, default=1)

    def handle(self, *args, **options):
        trials_path, dataset_path = Path(options['trials']), Path(options['dataset'])
        output_dir = Path(options['output_dir'])
        if not trials_path.is_file() or not dataset_path.is_file():
            raise CommandError('Both trial JSONL and frozen dataset files must exist.')
        if output_dir.exists():
            raise CommandError(f'Refusing to overwrite report directory: {output_dir}')
        try:
            trials = [json.loads(line) for line in trials_path.read_text(encoding='utf-8').splitlines() if line.strip()]
            dataset = json.loads(dataset_path.read_text(encoding='utf-8'))
            plan_path = trials_path.parent / 'plan.json'
            if plan_path.is_file():
                dataset['evaluation_plan'] = json.loads(plan_path.read_text(encoding='utf-8')).get(
                    'condition_order', [])
        except (OSError, json.JSONDecodeError) as error:
            raise CommandError(f'Could not read evaluation inputs: {error}') from error
        report = analyze(trials, dataset, seed=options['seed'])
        output_dir.mkdir(parents=True)
        (output_dir / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n',
                                                encoding='utf-8')
        (output_dir / 'report.md').write_text(render_report(report), encoding='utf-8')
        self.stdout.write(self.style.SUCCESS(
            f"Wrote report. Quality={report['quality_gate']['status']}; "
            f"benefit={report['benefit_gate']['status']}; recommendation: {report['recommendation']}"))
