# File: api.py
# Last updated: 2026-11-27
# Change: Serve read-only dashboard endpoints.
# Description: Project stored PostgreSQL monitoring results for the frontend.

import argparse
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from dotenv import load_dotenv
import psycopg
from psycopg.rows import dict_row


def metric(name, value=None, unit='', display=None):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if not math.isfinite(value) or (unit == '%' and not 0 <= value <= 100):
            value = None
    elif not isinstance(value, str):
        value = None
    return {
        'name': name, 'unit': unit, 'value': value,
        'display': (display or f'{value:g}{unit}' if isinstance(value, (int, float))
                    else value) if value is not None else None,
    }


def device_metrics(resources, router_details):
    metrics = []
    for resource in resources:
        name = resource.get('name', '')
        if name in ('CPU', 'Memory', 'RAM', 'NAS uptime', 'System uptime', 'SNMP agent uptime') or (
            name.startswith(('Volume ', 'Storage ')) and name.endswith(' usage')
        ):
            metrics.append(metric('Memory' if name == 'RAM' else name, resource.get('value'), resource.get('unit', ''),
                                  resource.get('display')))

    # RouterOS readings in existing snapshots are stored in the check summary.
    for details in router_details:
        match = re.match(
            r'^(?:WARNING: [^;]+?\. )?CPU (\d+(?:\.\d+)?)%; '
            r'Memory (\d+(?:\.\d+)?)% used \([^;]+\); '
            r'Disk (\d+(?:\.\d+)?)% used \([^;]+\)', details,
        )
        if not match:
            continue
        for name, value in zip(('CPU', 'Memory', 'Disk'), match.groups()):
            metrics.append(metric(name, float(value), '%'))
        uptime = re.search(r'; uptime: ([0-9wdhms:.]+)$', details)
        if uptime:
            metrics.append(metric('Uptime', uptime[1]))
        break
    return metrics


ROUTER_DETAILS = """
    ARRAY(SELECT c.details FROM monitoring_checks c
          WHERE c.device_id = d.id AND c.resource AND c.ok ORDER BY c.id)
"""


def get_devices(connection, run_id):
    rows = connection.execute(f'''
        SELECT d.id, d.name, d.ok, d.resources, {ROUTER_DETAILS} AS router_details
        FROM monitoring_devices d WHERE d.run_id = %s ORDER BY d.id
    ''', (run_id,)).fetchall()
    checks = {}
    for row in connection.execute('''
        SELECT c.device_id, c.name, c.status FROM monitoring_checks c
        JOIN monitoring_devices d ON d.id = c.device_id
        WHERE d.run_id = %s ORDER BY c.id
    ''', (run_id,)):
        checks.setdefault(row.pop('device_id'), []).append(row)
    devices = []
    for row in rows:
        resources = row['resources']
        results = checks.get(row['id'], [])
        statuses = {check['status'] for check in results}
        status = ('offline' if not row['ok'] else 'warning' if 'WARN' in statuses else
                  'online' if 'OK' in statuses else 'unavailable')
        omada = []
        for resource in resources:
            name = resource.get('name', '')
            if name.startswith('Device ') and isinstance(resource.get('values'), dict):
                values = resource['values']
                omada.append({
                    'name': name.removeprefix('Device '),
                    **{key: values.get(key) for key in ('model', 'status', 'uptime', 'cpuUtil', 'memUtil')},
                })
        devices.append({
            'name': row['name'], 'status': status, 'checks': results,
            'metrics': device_metrics(resources, row['router_details']), 'omadaDevices': omada,
        })
    return devices


def overview(connection):
    latest = connection.execute('''
        SELECT id, recorded_at FROM monitoring_runs ORDER BY recorded_at DESC, id DESC LIMIT 1
    ''').fetchone()
    success = connection.execute('''
        SELECT max(recorded_at) AS recorded_at FROM monitoring_runs WHERE successful_devices > 0
    ''').fetchone()
    return {
        'recordedAt': latest['recorded_at'].isoformat() if latest else None,
        'lastSuccessfulAt': success['recorded_at'].isoformat() if success['recorded_at'] else None,
        'devices': get_devices(connection, latest['id']) if latest else [],
    }


def history(connection, device, hours):
    rows = connection.execute(f'''
        SELECT r.recorded_at, d.ok, d.resources, {ROUTER_DETAILS} AS router_details
        FROM (
            SELECT id, recorded_at FROM monitoring_runs WHERE recorded_at >= now() - %s
            ORDER BY recorded_at DESC, id DESC LIMIT 10080
        ) r
        LEFT JOIN LATERAL (
            SELECT id, ok, resources FROM monitoring_devices
            WHERE run_id = r.id AND name = %s ORDER BY id DESC LIMIT 1
        ) d ON true
        ORDER BY r.recorded_at, r.id
    ''', (timedelta(hours=hours), device))
    return {'points': [
        {
            'recordedAt': row['recorded_at'].isoformat(),
            'ok': row['ok'],
            'metrics': device_metrics(row['resources'] or [], row['router_details']),
        }
        for row in rows
    ]}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Request URLs can contain arbitrary user input.
        return

    def send_json(self, status, data):
        payload = json.dumps(data, allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path not in ('/api/overview', '/api/history'):
            return self.send_json(404, {'error': 'Endpoint not found'})
        if url.path == '/api/history':
            args = parse_qs(url.query)
            device = args.get('device', [''])[0]
            hours = args.get('hours', ['24'])[0]
            if not device or len(device) > 255 or hours not in ('24', '168'):
                return self.send_json(400, {'error': 'Provide a device and a 24 or 168 hour range'})
        try:
            with psycopg.connect(
                self.server.dsn, connect_timeout=5, row_factory=dict_row,
                options='-c default_transaction_read_only=on -c statement_timeout=8000',
            ) as connection:
                data = overview(connection) if url.path == '/api/overview' else history(connection, device, int(hours))
        except (psycopg.Error, OSError, ValueError) as exc:
            print(f'Dashboard query failed ({type(exc).__name__})', flush=True)
            return self.send_json(503, {'error': 'Monitoring data is temporarily unavailable'})
        self.send_json(200, data)


def main():
    load_dotenv(Path(__file__).with_name('.env'), override=False)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    dsn = os.environ.get('HOMELAB_API_POSTGRES_DSN', '').strip()
    if not dsn:
        parser.error('Set HOMELAB_API_POSTGRES_DSN for the dashboard database reader')
    with ThreadingHTTPServer((args.bind, args.port), Handler) as server:
        server.dsn = dsn
        print(f'Dashboard API listening on {args.bind}:{args.port}', flush=True)
        server.serve_forever()


if __name__ == '__main__':
    main()
