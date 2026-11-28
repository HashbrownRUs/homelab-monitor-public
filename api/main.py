# File: main.py
# Last updated: 2026-11-27
# Change: Serve the private FastAPI dashboard API.
# Description: Read stored monitoring results and acknowledge token-authenticated notifications.

from collections.abc import Iterator
from hashlib import sha256
from hmac import compare_digest
import logging
import os
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
import psycopg
from psycopg.rows import dict_row

from store import get_devices, history, latest_run, overview

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
logger = logging.getLogger(__name__)


@app.middleware('http')
async def prevent_caching(request, call_next):
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    return response


def read_connection() -> Iterator[psycopg.Connection]:
    dsn = os.environ.get('HOMELAB_POSTGRES_DSN', '').strip()
    if not dsn:
        raise HTTPException(503, 'Monitoring data is temporarily unavailable')
    try:
        with psycopg.connect(
            dsn, connect_timeout=5, row_factory=dict_row,
            options='-c default_transaction_read_only=on -c statement_timeout=8000',
        ) as connection:
            yield connection
    except (psycopg.Error, OSError) as exc:
        logger.warning('Dashboard database request failed (%s)', type(exc).__name__)
        raise HTTPException(503, 'Monitoring data is temporarily unavailable') from None


Reader = Annotated[psycopg.Connection, Depends(read_connection)]


@app.get('/api/health')
def health(connection: Reader):
    latest_run(connection)
    return {'status': 'ok'}


@app.get('/api/status')
@app.get('/api/overview')
def status(connection: Reader):
    return overview(connection)


@app.get('/api/devices')
def devices(connection: Reader):
    latest = latest_run(connection)
    return {'devices': get_devices(connection, latest['id']) if latest else []}


@app.get('/api/resources')
def resources(connection: Reader, device: Annotated[str | None, Query(min_length=1, max_length=255)] = None):
    latest = latest_run(connection)
    current = get_devices(connection, latest['id']) if latest else []
    return {
        'recordedAt': latest['recorded_at'].isoformat() if latest else None,
        'devices': [
            {'name': item['name'], 'metrics': item['metrics']}
            for item in current if device is None or item['name'] == device
        ],
    }


@app.get('/api/history')
def device_history(connection: Reader, device: Annotated[str, Query(min_length=1, max_length=255)],
                   hours: Literal['24', '168'] = '24'):
    return history(connection, device, int(hours))


@app.post('/api/webhook', status_code=204, response_class=Response)
def webhook(authorization: Annotated[str, Header()] = ''):
    expected = os.environ.get('WEBHOOK_TOKEN', '')
    if not expected:
        raise HTTPException(404, 'Webhook is disabled')
    scheme, _, supplied = authorization.partition(' ')
    # Compare fixed-length digests so the comparison also hides token length.
    valid = compare_digest(sha256(supplied.encode()).digest(), sha256(expected.encode()).digest())
    if scheme.lower() != 'bearer' or not valid:
        raise HTTPException(401, 'Invalid webhook token', headers={'WWW-Authenticate': 'Bearer'})
    # Acknowledge delivery without reading the body or triggering any work.
    return Response(status_code=204)
