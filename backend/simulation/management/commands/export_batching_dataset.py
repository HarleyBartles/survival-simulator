import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from simulation.batching_eval.dataset import export_dataset


class Command(BaseCommand):
    help = ('Export complete committed frozen decision requests. Groupable evidence is limited to event IDs '
            'in each person\'s current observations; historical records and shared room/location do not count.')

    def add_arguments(self, parser):
        parser.add_argument('--run-id', action='append', required=True,
                            help='Simulation run UUID. Repeat to include multiple runs.')
        parser.add_argument('--output', required=True, help='New JSON file path. Existing files are never overwritten.')

    def handle(self, *args, **options):
        path = Path(options['output']).expanduser()
        if path.exists():
            raise CommandError(f'Refusing to overwrite existing dataset: {path}')
        dataset = export_dataset(options['run_id'])
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.write_text(json.dumps(dataset, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        except OSError as error:
            raise CommandError(f'Could not write dataset: {error}') from error
        self.stdout.write(self.style.SUCCESS(
            f"Exported {dataset['source_counts']['boundaries']} boundaries and "
            f"{dataset['source_counts']['requests']} requests; exclusions={dataset['exclusions']}; "
            f"sha256={dataset['content_sha256']}"))
