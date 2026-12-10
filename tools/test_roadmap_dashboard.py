import unittest

from tools.roadmap_dashboard import percentage, roadmap_records


class RoadmapDashboardTests(unittest.TestCase):
    def test_exact_completed_plan_controls_stage_status_when_evidence_is_prose(self):
        roadmap = """## Current sequence
| Stage | Scope | Evidence |
| --- | --- | --- |
| 6d.4. Performance baseline | Measure the bounded baseline. | Merged in PR #69; the plan records its evidence. |
"""
        plans = [{"stage": "6d4", "status": "complete", "title": "Stage 6d.4 plan"}]

        rows = roadmap_records(roadmap, plans)

        self.assertEqual(rows[0]["status"], "complete")
        self.assertIsNone(rows[0]["active_plan"])

    def test_umbrella_stage_requires_a_plan_for_every_named_child(self):
        roadmap = """## Current sequence
| Stage | Scope | Evidence |
| --- | --- | --- |
| 6b. Shared work | Includes 6b.1 kitchen duty and 6b.2 housekeeping. | Complete: both child stages were delivered. |
"""
        plans = [
            {"stage": "6b1", "status": "complete", "title": "Kitchen plan"},
            {"stage": "6b1", "status": "complete", "title": "Kitchen follow-up"},
        ]

        rows = roadmap_records(roadmap, plans)

        self.assertEqual(rows[0]["status"], "pending")

    def test_jit_plan_can_make_stage_active_before_implementation_checklist_starts(self):
        roadmap = """## Current sequence
| Stage | Scope | Evidence |
| --- | --- | --- |
| 7a.2. Local provider | Add the local decision route. | JIT plan in progress; implementation follows review. |
"""
        plans = [{"stage": "7a2", "status": "todo", "title": "Stage 7a.2 plan"}]

        rows = roadmap_records(roadmap, plans)

        self.assertEqual(rows[0]["status"], "active")

    def test_unplanned_deferred_stage_keeps_its_roadmap_pending_status(self):
        roadmap = """## Current sequence
| Stage | Scope | Evidence |
| --- | --- | --- |
| 2c.3. Identity beliefs | Derive identity beliefs from encounters. | Pending until encounter events provide real evidence |
"""

        rows = roadmap_records(roadmap, [])

        self.assertEqual(rows[0]["status"], "pending")

    def test_active_substage_is_not_reported_as_active_for_its_sibling(self):
        roadmap = """## Current sequence
| Stage | Scope | Evidence |
| --- | --- | --- |
| 6d.1. Feasible options | Keep packet choices grounded. | Implementation in progress |
| 6d.2. Manager direction | Add task assignment. | Pending until 6d.1 completes |
"""
        plans = [{
            "stage": "6d1",
            "status": "in progress",
            "title": "Stage 6d.1 plan",
        }]

        rows = roadmap_records(roadmap, plans)

        self.assertEqual(rows[0]["status"], "active")
        self.assertEqual(rows[0]["active_plan"], "Stage 6d.1 plan")
        self.assertEqual(rows[1]["status"], "pending")
        self.assertIsNone(rows[1]["active_plan"])

    def test_incomplete_checklist_never_rounds_up_to_complete(self):
        self.assertEqual(percentage(10, 11), 91)
        self.assertEqual(percentage(284, 285), 99)
        self.assertEqual(percentage(285, 285), 100)


if __name__ == "__main__":
    unittest.main()
