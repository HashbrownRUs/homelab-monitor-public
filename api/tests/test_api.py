# File: test_api.py
# Last updated: 2026-11-27
# Change: Cover the dashboard API and optional webhook.
# Description: Test the HTTP contract with an isolated database adapter.

from datetime import datetime, timedelta, timezone
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
import psycopg

from main import app


STAMP = datetime(2026, 1, 1, tzinfo=timezone.utc)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        base_env = patch.dict(os.environ, {'HOMELAB_POSTGRES_DSN': 'dbname=test', 'WEBHOOK_TOKEN': ''})
        base_env.start()
        self.addCleanup(base_env.stop)
        connect = patch('main.psycopg.connect')
        self.connect = connect.start()
        self.addCleanup(connect.stop)
        self.connection = self.connect.return_value.__enter__.return_value

    def cursor(self, *, one=None, rows=()):
        cursor = MagicMock()
        cursor.fetchone.return_value = one
        cursor.fetchall.return_value = list(rows)
        cursor.__iter__.return_value = iter(rows)
        return cursor

    def test_health_uses_read_only_connection(self):
        self.connection.execute.return_value = self.cursor()
        response = self.client.get('/api/health')
        self.assertEqual(response.json(), {'status': 'ok'})
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertIn('default_transaction_read_only=on', self.connect.call_args.kwargs['options'])
        self.assertLessEqual(self.connect.call_args.kwargs['connect_timeout'], 5)

    def test_status_without_runs(self):
        self.connection.execute.side_effect = [self.cursor(), self.cursor(one={'recorded_at': None})]
        response = self.client.get('/api/status')
        self.assertEqual(response.json(), {'recordedAt': None, 'lastSuccessfulAt': None, 'devices': []})

    def current_results(self):
        return [
            self.cursor(one={'id': 7, 'recorded_at': STAMP}),
            self.cursor(rows=[{'id': 8, 'name': 'NAS', 'ok': True, 'router_details': [],
                              'resources': [{'name': 'RAM', 'unit': '%', 'value': 44}]}]),
            self.cursor(rows=[{'device_id': 8, 'name': 'Disk health', 'status': 'WARN'}]),
        ]

    def test_devices_and_resources_project_public_fields(self):
        self.connection.execute.side_effect = self.current_results()
        device = self.client.get('/api/devices').json()['devices'][0]
        self.assertEqual(device['status'], 'warning')
        self.assertEqual(device['checks'], [{'name': 'Disk health', 'status': 'WARN'}])
        self.connection.execute.side_effect = self.current_results()
        resources = self.client.get('/api/resources', params={'device': 'NAS'}).json()
        self.assertEqual(resources['devices'], [{'name': 'NAS', 'metrics': device['metrics']}])
        self.assertEqual(device['metrics'][0]['name'], 'Memory')
        self.assertEqual(device['metrics'][0]['value'], 44)

    def test_history_binds_inputs_and_preserves_missing_samples(self):
        device = "Router ' & NAS"
        self.connection.execute.return_value = self.cursor(rows=[
            {'recorded_at': STAMP, 'ok': None, 'resources': None, 'router_details': []},
            {'recorded_at': STAMP + timedelta(minutes=5), 'ok': True, 'resources': [],
             'router_details': ['WARNING: cpu 81% exceeds 80%. CPU 81.0%; '
                                'Memory 22.0% used (78/100 MiB free); '
                                'Disk 3.0% used (97/100 MiB free); uptime: 1d2h']},
        ])
        response = self.client.get('/api/history', params={'device': device, 'hours': '168'})
        self.assertEqual(response.status_code, 200)
        points = response.json()['points']
        self.assertIsNone(points[0]['ok'])
        self.assertEqual([metric['value'] for metric in points[1]['metrics']], [81, 22, 3, '1d2h'])
        query, parameters = self.connection.execute.call_args.args
        self.assertNotIn(device, query)
        self.assertEqual(parameters, (timedelta(hours=168), device))

    def test_history_rejects_missing_device_and_unsupported_range(self):
        self.assertEqual(self.client.get('/api/history').status_code, 422)
        self.assertEqual(self.client.get('/api/history?device=NAS&hours=5000').status_code, 422)
        self.connection.execute.assert_not_called()

    def test_database_error_is_generic(self):
        self.connection.execute.side_effect = psycopg.OperationalError('sensitive connection detail')
        response = self.client.get('/api/status')
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('sensitive', response.text)

    def test_webhook_is_disabled_without_a_token(self):
        self.assertEqual(self.client.post('/api/webhook').status_code, 404)
        self.connect.assert_not_called()

    def test_webhook_authenticates_and_only_acknowledges(self):
        with patch.dict(os.environ, {'WEBHOOK_TOKEN': 'test-fixture-token'}):
            self.assertEqual(self.client.post('/api/webhook').status_code, 401)
            incorrect = {'Authorization': 'Bearer invalid'}
            self.assertEqual(self.client.post('/api/webhook', headers=incorrect).status_code, 401)
            correct = {'Authorization': 'Bearer test-fixture-token'}
            response = self.client.post('/api/webhook', headers=correct, json={'text': 'Monitoring run complete'})
            self.assertEqual(response.status_code, 204)
            self.assertEqual(response.content, b'')
        self.connect.assert_not_called()
