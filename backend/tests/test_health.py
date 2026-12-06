from unittest.mock import patch

from django.db import OperationalError
from django.test import SimpleTestCase


class HealthTests(SimpleTestCase):
    def test_reports_healthy_when_database_is_reachable(self):
        with patch('config.views.connection.ensure_connection'):
            self.assertEqual(self.client.get('/api/health/').status_code, 200)

    def test_reports_unavailable_when_database_is_unreachable(self):
        with patch('config.views.connection.ensure_connection', side_effect=OperationalError('offline')):
            self.assertEqual(self.client.get('/api/health/').status_code, 503)
