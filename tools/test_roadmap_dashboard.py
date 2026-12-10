import unittest

from tools.roadmap_dashboard import percentage, roadmap_records


class RoadmapDashboardTests(unittest.TestCase):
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
