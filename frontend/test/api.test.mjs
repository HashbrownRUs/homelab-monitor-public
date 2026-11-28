import assert from 'node:assert/strict'
import { test } from 'node:test'
import { loadHistory, loadOverview } from '../src/api.ts'

test('loads an empty snapshot using the same-origin status endpoint', async (t) => {
  const controller = new AbortController()
  const snapshot = { recordedAt: null, lastSuccessfulAt: null, devices: [] }
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json(snapshot))

  assert.deepEqual(await loadOverview(controller.signal), snapshot)
  assert.deepEqual(fetch.mock.calls[0].arguments, [
    '/api/status', { signal: controller.signal, headers: { Accept: 'application/json' } },
  ])
})

test('encodes device names and range in history requests', async (t) => {
  const points = [{ recordedAt: '2026-01-01T00:00:00Z', ok: null, metrics: [] }]
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ points }))

  assert.deepEqual(await loadHistory('Router & NAS', '168', new AbortController().signal), { points })
  assert.equal(fetch.mock.calls[0].arguments[0], '/api/history?device=Router+%26+NAS&hours=168')
})

test('reports a failed response without exposing its body', async (t) => {
  t.mock.method(globalThis, 'fetch', async () => new Response('upstream details', { status: 503 }))

  await assert.rejects(loadOverview(new AbortController().signal), {
    message: 'Monitoring API returned HTTP 503.',
  })
})
