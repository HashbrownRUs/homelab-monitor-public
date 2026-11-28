export type Status = 'online' | 'warning' | 'offline' | 'unavailable'

export interface Metric {
  name: string
  value: number | string | null
  unit: string
  display: string | null
}

export interface Check {
  name: string
  status: string
}

export interface OmadaDevice {
  name: string
  model: string | null
  status: string | number | null
  uptime: string | number | null
  cpuUtil: string | number | null
  memUtil: string | number | null
}

export interface Device {
  name: string
  status: Status
  checks: Check[]
  metrics: Metric[]
  omadaDevices: OmadaDevice[]
}

export interface Overview {
  recordedAt: string | null
  lastSuccessfulAt: string | null
  devices: Device[]
}

export interface Point {
  recordedAt: string
  ok: boolean | null
  metrics: Metric[]
}

async function get<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, headers: { Accept: 'application/json' } })
  if (!response.ok) throw new Error(`Monitoring API returned HTTP ${response.status}.`)
  return response.json() as Promise<T>
}

export const loadOverview = (signal: AbortSignal) => get<Overview>('/api/status', signal)

export function loadHistory(device: string, hours: string, signal: AbortSignal) {
  const query = new URLSearchParams({ device, hours })
  return get<{ points: Point[] }>(`/api/history?${query}`, signal)
}
