from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from world.models import Run
from world.services import create_run


class ClearSimulationRunsTests(TestCase):
    def test_command_removes_run_state_without_touching_django_accounts(self):
        create_run(person_count=12, seed=20261210, provider="scripted")
        account = get_user_model().objects.create_user(username="operator")

        call_command("clear_simulation_runs", yes=True)

        self.assertEqual(Run.objects.count(), 0)
        self.assertTrue(get_user_model().objects.filter(pk=account.pk).exists())
