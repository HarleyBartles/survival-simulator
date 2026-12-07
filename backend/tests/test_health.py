from unittest.mock import patch

from django.db import OperationalError
from django.test import SimpleTestCase


class HealthTests(SimpleTestCase):
    def test_reports_healthy_when_database_is_reachable(self):
        with patch('config.views.connection.ensure_connection'), patch(
                'config.views.current_worker_status', return_value={'available': True, 'state': 'idle'}):
            response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['ready'])

    def test_reports_unavailable_when_database_is_unreachable(self):
        with patch('config.views.connection.ensure_connection', side_effect=OperationalError('offline')):
            response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.json()['ready'])

    def test_reports_api_and_database_healthy_when_worker_is_offline(self):
        with patch('config.views.connection.ensure_connection'), patch(
                'config.views.current_worker_status', return_value={'available': False, 'state': 'offline'}):
            response = self.client.get('/api/health/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['ready'])
        self.assertEqual(response.json()['worker']['state'], 'offline')
