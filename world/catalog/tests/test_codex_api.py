from django.test import TestCase
from django.urls import reverse

from world.codex import CONTRACT_ID, CONTRACT_VERSION


class CodexApiTests(TestCase):
    def test_codex_endpoint_exposes_the_complete_public_contract(self):
        response = self.client.get(reverse("catalog:codex"))

        self.assertEqual(response.status_code, 200)
        codex = response.json()
        self.assertEqual(codex["contract_id"], CONTRACT_ID)
        self.assertEqual(codex["contract_version"], CONTRACT_VERSION)
        self.assertIn("No current fatigue pressure", codex["pressures"]["fatigue"]["zero"])
        self.assertIn("Highest defined fatigue urgency", codex["pressures"]["fatigue"]["one"])
        self.assertIn("informs choice only", codex["traits"]["composure"]["mechanical_effect"])
        self.assertIn("Least able", codex["traits"]["composure"]["zero"])
        self.assertIn("Most able", codex["traits"]["composure"]["one"])
        self.assertIn("signed change", codex["terms"]["activity_effect"])
        self.assertIn("clamped to 0 through 1", codex["terms"]["activity_effect"])
        self.assertIn("privacy", codex["terms"])
        self.assertIn("0 means no privacy", codex["terms"]["privacy"])
        self.assertIn("1 means full privacy", codex["terms"]["privacy"])
        self.assertIn("0 means no social opportunity", codex["terms"]["social_opportunity"])
        self.assertEqual(codex["pressure_deferral_policy"]["first_review_seconds"], 900)
        self.assertEqual(codex["pressure_deferral_policy"]["maximum_review_seconds"], 14_400)
        self.assertIn("scheduled review", codex["terms"]["pressure_deferral"])
        self.assertIn("1 means the highest modeled opportunity", codex["terms"]["social_opportunity"])
        self.assertIn("source-attributed", codex["terms"]["evidence"])
        self.assertIn("Observed, reported, experienced, or generated", codex["terms"]["evidence_kind"])
        self.assertEqual(codex["activities"]["rest"]["duration_seconds"], 1200)
        self.assertEqual(codex["intentions"]["recreation"]["label"], "Find recreation")
        self.assertEqual(codex["settings"]["private"]["privacy"], 0.95)
        self.assertIn("first_aid_attendant", codex["staff_jobs"])
        self.assertIn("restaurant_bar_attendant", codex["staff_jobs"])
        self.assertIn("maintenance_technician", codex["staff_jobs"])
        self.assertEqual(codex["staff_job_families"]["head_chef"], "kitchen")
        self.assertEqual(codex["staff_job_families"]["cook"], "kitchen")
        self.assertIn("r_overnight_cook", codex["staff_schedules"])
        self.assertIn("r_overnight_head_chef", codex["staff_schedules"])
        self.assertIn("coverage_overnight", codex["staff_shifts"])
