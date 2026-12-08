"""Opt-in call-tree profiling for offline timing evaluations."""

import cProfile
import pstats

from .runner import run_scenario


def profile_scenario(*args, top_n=20, **kwargs):
    """Run one scenario under cProfile and summarize hot functions and copy work."""
    if not isinstance(top_n, int) or isinstance(top_n, bool) or top_n <= 0:
        raise ValueError('top_n must be a positive integer')
    profiler = cProfile.Profile()
    result = profiler.runcall(run_scenario, *args, **kwargs)
    stats = pstats.Stats(profiler)
    entries = []
    deepcopy_profile = None
    next_boundary_profile = None

    for (filename, line, name), (primitive_calls, total_calls,
                                 self_seconds, cumulative_seconds, _) in stats.stats.items():
        entry = {'function': name, 'file': filename, 'line': line,
                 'primitive_calls': primitive_calls, 'calls': total_calls,
                 'self_seconds': round(self_seconds, 6),
                 'cumulative_seconds': round(cumulative_seconds, 6)}
        entries.append(entry)
        if name == 'deepcopy' and filename.replace('\\', '/').endswith('/copy.py'):
            deepcopy_profile = entry
        elif name == 'next_boundary' and filename.replace('\\', '/').endswith('/schedule.py'):
            next_boundary_profile = entry

    entries.sort(key=lambda item: (-item['cumulative_seconds'], item['file'],
                                   item['line'], item['function']))
    return result, {
        'profiled_total_seconds': round(stats.total_tt, 6),
        'deepcopy': deepcopy_profile or {'calls': 0, 'self_seconds': 0.0,
                                          'cumulative_seconds': 0.0},
        'next_boundary': next_boundary_profile or {'calls': 0, 'self_seconds': 0.0,
                                                   'cumulative_seconds': 0.0},
        'top_functions': entries[:top_n],
    }
