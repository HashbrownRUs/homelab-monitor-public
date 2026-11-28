# File: database.py
# Last updated: 2026-11-25
# Change: Store the successful device count for each run.
# Description: Store a run, device snapshots and check results in one transaction.

from datetime import datetime
import sys


def check_row(device_id: int, check: dict) -> tuple:
    ok = check['ok']
    status = check.get('status') or (
        'WARN' if check.get('warning') else
        {True: 'OK', False: 'FAIL', None: 'UNAVAILABLE'}[ok]
    )
    return device_id, check['name'], status, ok, check['details'], check.get('resource', False)


def store_run(conninfo: str, timestamp: datetime, devices: list[dict]) -> None:
    """Persist the completed run, reporting database errors to stderr."""
    try:
        import psycopg
        from psycopg.types.json import Jsonb
    except ImportError:
        print('Unable to save monitoring run to PostgreSQL (Psycopg unavailable)', file=sys.stderr)
        return

    try:
        successful_devices = sum(device['ok'] for device in devices)
        with psycopg.connect(conninfo, connect_timeout=5) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    '''INSERT INTO monitoring_runs (recorded_at, successful_devices)
                       VALUES (%s, %s) RETURNING id''',
                    (timestamp, successful_devices),
                )
                run_id = cursor.fetchone()[0]
                for device in devices:
                    cursor.execute(
                        '''INSERT INTO monitoring_devices
                           (run_id, name, ok, resources, coverage, capabilities)
                           VALUES (%s, %s, %s, %s, %s, %s) RETURNING id''',
                        (run_id, device['name'], device['ok'],
                         Jsonb(device.get('resources', [])), Jsonb(device.get('coverage', [])),
                         Jsonb(device.get('capabilities', {}))),
                    )
                    device_id = cursor.fetchone()[0]
                    cursor.executemany(
                        '''INSERT INTO monitoring_checks
                           (device_id, name, status, ok, details, resource)
                           VALUES (%s, %s, %s, %s, %s, %s)''',
                        [check_row(device_id, check) for check in device['checks']],
                    )
    except (psycopg.Error, OSError, TypeError, ValueError) as exc:
        # Connection and SQL errors can include sensitive connection or row data.
        code = getattr(exc, 'sqlstate', None) or type(exc).__name__
        print(f'Unable to save monitoring run to PostgreSQL ({code})', file=sys.stderr)
