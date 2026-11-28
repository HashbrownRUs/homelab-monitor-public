# File: store.py
# Last updated: 2026-11-27
# Change: Share read-only queries across dashboard endpoints.
# Description: Project stored PostgreSQL monitoring results for the frontend.

from datetime import timedelta
import math
import re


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
        if name in ('CPU', 'Memory', 'RAM', 'Disk', 'Uptime', 'NAS uptime', 'System uptime', 'SNMP agent uptime') or (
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
    ARRAY(SELECT c.details FROM public.monitoring_checks c
          WHERE c.device_id = d.id AND c.resource AND c.ok ORDER BY c.id)
"""


def get_devices(connection, run_id):
    rows = connection.execute(f'''
        SELECT d.id, d.name, d.ok, d.resources, {ROUTER_DETAILS} AS router_details
        FROM public.monitoring_devices d WHERE d.run_id = %s ORDER BY d.id
    ''', (run_id,)).fetchall()
    checks = {}
    for row in connection.execute('''
        SELECT c.device_id, c.name, c.status FROM public.monitoring_checks c
        JOIN public.monitoring_devices d ON d.id = c.device_id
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


def latest_run(connection):
    return connection.execute('''
        SELECT id, recorded_at FROM public.monitoring_runs ORDER BY recorded_at DESC, id DESC LIMIT 1
    ''').fetchone()


def overview(connection):
    latest = latest_run(connection)
    success = connection.execute('''
        SELECT max(recorded_at) AS recorded_at FROM public.monitoring_runs WHERE successful_devices > 0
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
            SELECT id, recorded_at FROM public.monitoring_runs WHERE recorded_at >= now() - %s
            ORDER BY recorded_at DESC, id DESC LIMIT 10080
        ) r
        LEFT JOIN LATERAL (
            SELECT id, ok, resources FROM public.monitoring_devices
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
