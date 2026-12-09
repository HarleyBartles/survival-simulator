"""Run an opt-in multi-seed evaluation of the v17 hotel lead-up."""

from collections import Counter
from statistics import mean
from time import perf_counter

from django.core.management.base import BaseCommand, CommandError

from simulation.domain.v17_bootstrap import generate_bootstrap_scenario


class Command(BaseCommand):
    help = 'Evaluate deterministic hotel bootstrap invariants across a bounded seed range.'

    def add_arguments(self, parser):
        parser.add_argument('--seeds', type=int, default=100)
        parser.add_argument('--first-seed', type=int, default=1)

    def handle(self, *args, **options):
        seed_count = options['seeds']
        first_seed = options['first_seed']
        if seed_count < 1 or seed_count > 10000:
            raise CommandError('--seeds must be between 1 and 10000')

        event_counts = []
        history_counts = []
        need_totals = Counter()
        need_values = {name: [] for name in ('hunger', 'thirst', 'fatigue', 'recreation')}
        location_counts = Counter()
        activity_counts = Counter()
        intention_counts = Counter()
        failures = []
        started = perf_counter()
        for seed in range(first_seed, first_seed + seed_count):
            state = generate_bootstrap_scenario(seed)
            people = state['people']
            infected = [person for person in people.values()
                        if person['infection']['status'] == 'bitten']
            if len(people) != 100:
                failures.append({'seed': seed, 'invariant': 'population_is_100',
                                 'actual': len(people)})
            if len(infected) != 1:
                failures.append({'seed': seed, 'invariant': 'one_initial_infection',
                                 'actual': len(infected)})
            for person_id, person in people.items():
                for invariant, passed, actual in (
                        ('adult_only', person.get('age', 18) >= 18, person.get('age')),
                        ('sheltered_at_handoff', person['location'] in state['locations'],
                         person['location']),
                        ('nonnegative_needs', all(value >= 0 for value in person['needs'].values()),
                         person['needs'])):
                    if not passed:
                        failures.append({'seed': seed, 'person_id': person_id,
                                         'invariant': invariant, 'actual': actual})
                for need, value in person['needs'].items():
                    need_totals[need] += value
                    if need in need_values:
                        need_values[need].append(value)
                history_counts.append(len(person.get('history', [])))
                location_counts[person['location']] += 1
                intention = person.get('intention')
                intention_counts[(intention or {}).get('kind', 'none')] += 1
            event_counts.append(len(state['bootstrap']['events']))
            activity_counts.update(
                event['data'].get('activity') or event['data'].get('meal')
                for event in state['bootstrap']['events']
                if event['data'].get('activity') or event['data'].get('meal'))

        elapsed = perf_counter() - started
        self.stdout.write(self.style.SUCCESS(
            f'Evaluated {seed_count} seeds ({first_seed} to {first_seed + seed_count - 1}).'))
        self.stdout.write(f'Bootstrap generation: {elapsed:.2f}s total, '
                          f'{elapsed / seed_count:.3f}s per run')
        self.stdout.write(f'Events per run: mean={mean(event_counts):.1f}, '
                          f'min={min(event_counts)}, max={max(event_counts)}')
        self.stdout.write(f'History entries per person: mean={mean(history_counts):.1f}, '
                          f'min={min(history_counts)}, max={max(history_counts)}')
        self.stdout.write('Mean needs: ' + ', '.join(
            f'{need}={value / (seed_count * 100):.1f}'
            for need, value in sorted(need_totals.items())))
        for need, values in sorted(need_values.items()):
            self.stdout.write(f'{need}: min={min(values)}, mean={mean(values):.1f}, '
                              f'max={max(values)}')
        self.stdout.write('Final locations: ' + ', '.join(
            f'{name}={count}' for name, count in sorted(location_counts.items())))
        self.stdout.write('Intentions: ' + ', '.join(
            f'{name}={count}' for name, count in sorted(intention_counts.items())))
        self.stdout.write('Activity kinds: ' + ', '.join(
            f'{name}={count}' for name, count in sorted(activity_counts.items())))
        self.stdout.write(f'Invariant failures: {len(failures)}')
        for failure in failures[:50]:
            self.stdout.write(str(failure))
