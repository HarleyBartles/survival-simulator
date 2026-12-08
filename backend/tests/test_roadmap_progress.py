from simulation.api import build_roadmap_progress


def test_roadmap_progress_counts_statuses_and_checkboxes_from_source_files(tmp_path):
    plans = tmp_path / '.agents' / 'plans' / 'people-routines-history'
    plans.mkdir(parents=True)
    (plans / 'roadmap.md').write_text(
        '| 6a | First plan | complete | `6a.md` | `abc` | #1 | clean | done |\n'
        '| 6b | Later plan | pending | Write JIT after 6a | - | future | - | draft |\n'
        '| 6c | Missing plan | pending | `6c.md` | - | future | - | draft |\n',
        encoding='utf-8',
    )
    (plans / '6a.md').write_text('- [X] Implemented\n- [ ] Still to do\n', encoding='utf-8')

    progress = build_roadmap_progress(tmp_path)

    assert (progress['plan_complete'], progress['plan_total']) == (1, 3)
    assert (progress['task_complete'], progress['task_total']) == (1, 2)
    assert progress['plans'][0]['tasks'] == [
        {'text': 'Implemented', 'complete': True},
        {'text': 'Still to do', 'complete': False},
    ]
    assert progress['plans'][1]['path'] is None
    assert progress['plans'][2]['path'] is None
    assert progress['plans'][2]['plan_file_status'] == 'missing'


def test_roadmap_progress_aggregates_checklists_for_multiple_plan_files(tmp_path):
    plans = tmp_path / '.agents' / 'plans' / 'people-routines-history'
    plans.mkdir(parents=True)
    (plans / 'roadmap.md').write_text(
        '| 6c | Shared work | in_progress | `06c-main.md`; '
        '[attention follow-up](06c-follow-up.md) | - | #1 | open | work |\n',
        encoding='utf-8',
    )
    (plans / '06c-main.md').write_text('- [x] Base work\n- [ ] Checkpoint\n', encoding='utf-8')
    (plans / '06c-follow-up.md').write_text('- [x] Attention fix\n', encoding='utf-8')

    progress = build_roadmap_progress(tmp_path)

    plan = progress['plans'][0]
    assert plan['plan_file_status'] == 'present'
    assert plan['paths'] == ['06c-main.md', '06c-follow-up.md']
    assert (plan['task_complete'], plan['task_total']) == (2, 3)
    assert (progress['task_complete'], progress['task_total']) == (2, 3)
