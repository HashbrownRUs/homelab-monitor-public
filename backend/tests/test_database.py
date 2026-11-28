# File: test_database.py
# Last updated: 2026-11-25
# Change: Verify run inserts count successful devices.
# Description: Exercise PostgreSQL storage with a mocked connection.

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import psycopg

from database import check_row, store_run
import monitor


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.timestamp = datetime(2026, 11, 22, tzinfo=timezone.utc)
        self.check = {'name': "NAS 'health'", 'ok': False, 'details': 'No ICMP reply'}

    def test_check_status_conversion(self):
        for ok, extra, expected in (
            (True, {}, 'OK'),
            (True, {'warning': True}, 'WARN'),
            (False, {}, 'FAIL'),
            (None, {}, 'UNAVAILABLE'),
            (None, {'status': 'N/A'}, 'N/A'),
        ):
            with self.subTest(expected=expected):
                check = dict(self.check, ok=ok, resource=True, **extra)
                self.assertEqual(check_row(7, check),
                                 (7, check['name'], expected, ok, 'No ICMP reply', True))

    @patch('psycopg.connect')
    def test_inserts_run_device_and_checks_with_bound_values(self, connect):
        connection = connect.return_value
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [(42,), (7,), (8,)]
        resources = [{'name': 'CPU', 'value': 12.5, 'unit': '%'}]
        coverage = [{'name': 'CPU', 'status': 'SUPPORTED'}]
        capabilities = {'cpu': True}
        store_run('dbname=test', self.timestamp, [
            {'name': "NAS 'one'", 'ok': False, 'checks': [self.check], 'resources': resources,
             'coverage': coverage, 'capabilities': capabilities},
            {'name': 'router', 'ok': True, 'checks': [dict(self.check, ok=True)] * 2},
        ])
        connect.assert_called_once_with('dbname=test', connect_timeout=5)
        run, nas, router = [call.args for call in cursor.execute.call_args_list]
        self.assertIn('(recorded_at, successful_devices)', run[0])
        self.assertIn('VALUES (%s, %s) RETURNING id', run[0])
        self.assertEqual(run[1], (self.timestamp, 1))
        self.assertIn('VALUES (%s, %s, %s, %s, %s, %s)', nas[0])
        self.assertEqual(nas[1][:3], (42, "NAS 'one'", False))
        self.assertEqual([value.obj for value in nas[1][3:]], [resources, coverage, capabilities])
        self.assertEqual([value.obj for value in router[1][3:]], [[], [], {}])
        first_checks, second_checks = [call.args for call in cursor.executemany.call_args_list]
        self.assertIn('VALUES (%s, %s, %s, %s, %s, %s)', first_checks[0])
        self.assertEqual(first_checks[1], [(7, self.check['name'], 'FAIL', False, 'No ICMP reply', False)])
        self.assertEqual([row[0] for row in second_checks[1]], [8, 8])
        connection.__exit__.assert_called_once_with(None, None, None)

    @patch('psycopg.connect')
    def test_insertion_failure_exits_transaction_with_error(self, connect):
        connection = connect.return_value
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [(42,), (7,)]
        error = psycopg.errors.UndefinedTable('sensitive error detail')
        cursor.executemany.side_effect = error
        with redirect_stderr(StringIO()) as stderr:
            store_run('dbname=test', self.timestamp,
                      [{'name': 'NAS', 'ok': False, 'checks': [self.check]}])
        self.assertIs(connection.__exit__.call_args.args[1], error)
        self.assertIn('42P01', stderr.getvalue())
        self.assertNotIn('sensitive error detail', stderr.getvalue())

    @patch('monitor.load_dotenv')
    @patch('monitor.execute', return_value=(True, 'ICMP reply'))
    @patch('psycopg.connect', side_effect=psycopg.OperationalError('sensitive connection detail'))
    def test_connection_failure_preserves_normal_monitor_outputs(self, connect, execute, load_dotenv):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            config = path / 'config.json'
            state = path / 'state.json'
            config.write_text(json.dumps({
                'log_directory': directory,
                'devices': [{'name': 'NAS', 'checks': [{'type': 'ping'}]}],
            }), encoding='utf-8')
            args = ['monitor.py', '--config', str(config), '--state', str(state), '--json']
            for conninfo in ('dbname=test', ''):
                with self.subTest(configured=bool(conninfo)):
                    connect.reset_mock()
                    with (patch('sys.argv', args),
                          patch.dict('os.environ', {'HOMELAB_POSTGRES_DSN': conninfo,
                                                    'HOMELAB_WEBHOOK_URL': ''}),
                          redirect_stdout(StringIO()) as stdout, redirect_stderr(StringIO()) as stderr):
                        self.assertEqual(monitor.main(), 0)
                    self.assertTrue(json.loads(stdout.getvalue())['devices'][0]['ok'])
                    self.assertEqual(json.loads(state.read_text(encoding='utf-8')), {'NAS': {'ping': True}})
                    for filename in ('latest.log', 'history.log'):
                        self.assertIn('ICMP reply', (path / filename).read_text(encoding='utf-8'))
                    if conninfo:
                        connect.assert_called_once()
                        self.assertIn('OperationalError', stderr.getvalue())
                        self.assertNotIn('sensitive connection detail', stderr.getvalue())
                    else:
                        connect.assert_not_called()
                        self.assertEqual(stderr.getvalue(), '')
