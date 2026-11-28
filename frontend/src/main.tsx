import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { loadHistory, loadOverview, type Check, type Device, type Overview, type Point, type Status } from './api'
import './style.css'

const labels: Record<Status, string> = {
  online: 'Online', warning: 'Warning', offline: 'Offline', unavailable: 'Unavailable',
}
const categories = ['Overview', 'Compute', 'Network', 'Storage', 'Databases'] as const
type Category = typeof categories[number]
const iconPaths = {
  Overview: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  Compute: 'M3 4h18v7H3z M3 13h18v7H3z M6 7.5h1 M6 16.5h1',
  Network: 'M12 8v5 M5 17v-4h14v4 M9 3h6v5H9z M2 17h6v4H2z M16 17h6v4h-6z',
  Storage: 'M3 13l3-9h12l3 9v7H3z M3 13h18 M6 16.5h1',
  Databases: 'M21 6c0 4-18 4-18 0s18-4 18 0v12c0 4-18 4-18 0V6 M3 12c0 4 18 4 18 0',
  pulse: 'M2 12h4l3-7 5 14 3-7h5',
  refresh: 'M20 11a8 8 0 1 0-2 6 M20 5v6h-6',
  sun: 'M12 3v2m0 14v2M3 12h2m14 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2 M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  moon: 'M20 15A8 8 0 0 1 9 4a8 8 0 1 0 11 11Z',
}

function Icon({ name }: { name: keyof typeof iconPaths }) {
  return <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={iconPaths[name]} /></svg>
}

const timestamp = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const shortDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
const formatTime = (value: string | null) => value ? timestamp.format(new Date(value)) : 'Unavailable'

function Badge({ status }: { status: Status }) {
  return <span className={`badge ${status}`}><i />{labels[status]}</span>
}

function checkStatus(check: Check): Status {
  return ({ OK: 'online', WARN: 'warning', FAIL: 'offline' } as Record<string, Status>)[check.status] ?? 'unavailable'
}

function group(device: Device): Exclude<Category, 'Overview' | 'Databases'> {
  const identity = [device.name, ...device.checks.map(check => check.name)].join(' ')
  if (/asustor|\bnas\b/i.test(identity)) return 'Storage'
  if (/mikrotik|omada|router|switch|access point/i.test(identity)) return 'Network'
  return 'Compute'
}

function isDisk(name: string) {
  return /^(Disk|Volume |Storage )/.test(name)
}

function MetricCell({ display }: { display?: string | null }) {
  return <span className={display ? 'metric-value' : 'muted'}>{display ?? '—'}</span>
}

function DeviceTable({ devices, selected, onSelect }: { devices: Device[]; selected: string; onSelect: (name: string) => void }) {
  if (!devices.length) return <div className="empty">No devices recorded in this view.</div>
  return <div className="scroll"><table>
    <thead><tr><th>Device</th><th>Status</th><th>CPU</th><th>Memory</th><th>Disk</th><th>Uptime</th></tr></thead>
    <tbody>{devices.map(device => {
      const read = (name: string) => device.metrics.find(metric => metric.name === name)?.display
      const disks = device.metrics.filter(metric => isDisk(metric.name) && metric.value !== null)
      const disk = disks.reduce<(typeof disks)[number] | undefined>((highest, metric) =>
        !highest || Number(metric.value) > Number(highest.value) ? metric : highest, undefined)
      const uptime = device.metrics.find(metric => /uptime/i.test(metric.name) && metric.value !== null)
      return <tr key={device.name} className={device.name === selected ? 'selected' : ''}>
        <th scope="row"><button type="button" className="device-button" onClick={() => onSelect(device.name)} aria-pressed={device.name === selected}>
          <span className="device-icon"><Icon name={group(device)} /></span>
          <span>{device.name}<small>{group(device)}</small></span>
        </button></th>
        <td><Badge status={device.status} /></td>
        <td><MetricCell display={read('CPU')} /></td>
        <td><MetricCell display={read('Memory')} /></td>
        <td title={disk?.name}><MetricCell display={typeof disk?.value === 'number' ? `${disk.value.toFixed(1)}%` : disk?.display} /></td>
        <td><MetricCell display={uptime?.display} /></td>
      </tr>
    })}</tbody>
  </table></div>
}

function Details({ device }: { device: Device }) {
  return <section className="panel">
    <div className="panel-head"><div><h2>{device.name}</h2><p>Checks and resource readings from the latest run</p></div><Badge status={device.status} /></div>
    <div className="detail-grid">
      <ul className="readings">{device.checks.map((check, index) => <li key={index}><span>{check.name}</span><Badge status={checkStatus(check)} /></li>)}
        {device.checks.length === 0 && <li className="muted">No checks recorded.</li>}
      </ul>
      <ul className="readings">{device.metrics.map((metric, index) => <li key={index}><span>{metric.name}</span><MetricCell display={metric.display ?? 'Unavailable'} /></li>)}
        {device.metrics.length === 0 && <li className="muted">No resource readings recorded.</li>}
      </ul>
    </div>
    {device.omadaDevices.length > 0 && <div className="omada">
      <h3>Omada network devices</h3>
      <div className="scroll"><table><thead><tr><th>Device</th><th>Model</th><th>Controller status</th><th>CPU</th><th>Memory</th><th>Uptime</th></tr></thead>
        <tbody>{device.omadaDevices.map((entry, index) => <tr key={index}><th scope="row">{entry.name}</th>
          {[entry.model, entry.status, entry.cpuUtil, entry.memUtil, entry.uptime].map((value, column) =>
            <td key={column}>{value ?? '—'}</td>)}
        </tr>)}</tbody>
      </table></div>
    </div>}
  </section>
}

const databaseChecks = [
  ['PostgreSQL', /postgre(?:sql|s)/i],
  ['MySQL', /mysql/i],
  ['SQL Server', /sql[ _-]*server|mssql/i],
] as const

function Databases({ devices }: { devices: Device[] }) {
  return <section className="panel"><div className="panel-head">
    <div><h2>Database availability</h2><p>Results from configured service checks</p></div><Icon name="Databases" />
  </div><div className="database-grid">{databaseChecks.map(([name, pattern]) => {
    const checks = devices.flatMap(device => device.checks.filter(check => pattern.test(check.name))
      .map(check => ({ device: device.name, check })))
    return <div className="database" key={name}><h3>{name}</h3>
      {checks.length ? checks.map(({ device, check }, index) => <div className="database-result" key={index}>
        <span className="muted">{device}</span><Badge status={checkStatus(check)} />
      </div>) : <Badge status="unavailable" />}
    </div>
  })}</div></section>
}

function useHistory(device: string, hours: string, revision: number) {
  const [result, setResult] = useState<{ key: string; points?: Point[]; error?: boolean }>()
  const key = JSON.stringify([device, hours, revision])
  useEffect(() => {
    if (!device) return
    const controller = new AbortController()
    loadHistory(device, hours, controller.signal).then(({ points }) => {
      if (!controller.signal.aborted) setResult({ key, points })
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ key, error: true })
    })
    return () => controller.abort()
  }, [device, hours, key])
  return result?.key === key ? result : undefined
}

function Chart({ points, series }: { points: Point[]; series: string }) {
  const availability = series === 'availability'
  const values = points.map(point => {
    if (availability) return point.ok === null ? null : point.ok ? 100 : 0
    const value = point.metrics.find(metric => metric.name === series && metric.unit === '%')?.value
    return typeof value === 'number' ? value : null
  })
  const readings = values.filter(value => value !== null)
  if (readings.length === 0) return <div className="empty">No readings in this time range.</div>
  const start = Date.parse(points[0].recordedAt)
  const end = Date.parse(points[points.length - 1].recordedAt)
  const segments: string[][] = []
  let segment: string[] = []
  values.forEach((value, index) => {
    if (value === null) {
      segment = []
      return
    }
    if (!segment.length) segments.push(segment)
    const x = start === end ? 350 : 700 * (Date.parse(points[index].recordedAt) - start) / (end - start)
    segment.push(`${x.toFixed(2)},${(156 - value * 1.5).toFixed(2)}`)
  })
  const latest = readings[readings.length - 1]
  return <figure className="chart">
    <figcaption><strong>{availability ? (latest ? 'Passed' : 'Failed') : `${latest.toFixed(1)}%`}</strong><span>Latest recorded value · {readings.length} {readings.length === 1 ? 'sample' : 'samples'}</span></figcaption>
    <div className="plot">
      <div className="axis">{(availability ? ['Pass', '', 'Fail'] : ['100%', '50%', '0%']).map((text, index) => <span key={index}>{text}</span>)}</div>
      <div className="plot-body">
        <svg viewBox="0 0 700 162" preserveAspectRatio="none" role="img" aria-label={availability ? 'Historic device check outcomes' : `${series} usage history`}>
          {[6, 81, 156].map(y => <line key={y} x1="0" x2="700" y1={y} y2={y} className="grid-line" />)}
          {segments.map((points, index) => points.length === 1
            ? <circle key={index} cx={points[0].split(',')[0]} cy={points[0].split(',')[1]} r="4" className="plot-dot" />
            : <polyline key={index} points={points.join(' ')} className="plot-line" vectorEffect="non-scaling-stroke" />)}
        </svg>
        <div className="chart-dates"><span>{shortDate.format(start)}</span>{end !== start && <span>{shortDate.format(end)}</span>}</div>
      </div>
    </div>
    <details className="sample-list"><summary>Recent samples</summary><ul>{points.map((point, index) => ({ point, value: values[index] })).slice(-10).reverse().map(({ point, value }, index) =>
      <li key={index}><time dateTime={point.recordedAt}>{formatTime(point.recordedAt)}</time><span>{value === null ? 'Unavailable' : availability ? (value ? 'Passed' : 'Failed') : `${value.toFixed(1)}%`}</span></li>)}</ul></details>
  </figure>
}

function History({ device, revision }: { device: Device; revision: number }) {
  const [hours, setHours] = useState('24')
  const [metric, setMetric] = useState('availability')
  const [retry, setRetry] = useState(0)
  const result = useHistory(device.name, hours, revision + retry)
  const choices = [...new Set([
    ...device.metrics, ...(result?.points ?? []).flatMap(point => point.metrics),
  ].filter(metric => metric.unit === '%').map(metric => metric.name))]
  const selectedMetric = choices.includes(metric) ? metric : 'availability'
  return <section className="panel">
    <div className="panel-head history-head"><div><h2>Monitoring history</h2><p>{device.name}</p></div>
      <div className="controls">
        <select aria-label="History metric" value={selectedMetric} onChange={event => setMetric(event.target.value)}>
          <option value="availability">Check outcome</option>{choices.map(name => <option value={name} key={name}>{name}</option>)}
        </select>
        <select aria-label="History time range" value={hours} onChange={event => setHours(event.target.value)}>
          <option value="24">Last 24 hours</option><option value="168">Last 7 days</option>
        </select>
      </div>
    </div>
    {!result ? <div className="empty" role="status">Loading monitoring history…</div> :
      result.error ? <div className="empty" role="alert">Monitoring history is unavailable. <button onClick={() => setRetry(value => value + 1)}>Retry</button></div> :
        <Chart points={result.points ?? []} series={selectedMetric} />}
  </section>
}

function App() {
  const [category, setCategory] = useState<Category>('Overview')
  const [status, setStatus] = useState<Status | null>(null)
  const [selected, setSelected] = useState('')
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem('homelab-theme')
    return saved ? saved === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
  })
  const [overview, setOverview] = useState<Overview>()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    localStorage.setItem('homelab-theme', dark ? 'dark' : 'light')
  }, [dark])
  useEffect(() => {
    const controller = new AbortController()
    loadOverview(controller.signal).then(data => {
      if (controller.signal.aborted) return
      setOverview(data)
      setError(false)
    }).catch(() => {
      if (!controller.signal.aborted) setError(true)
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [revision])
  useEffect(() => {
    const timer = window.setInterval(() => setRevision(value => value + 1), 60000)
    return () => window.clearInterval(timer)
  }, [])
  const devices = overview?.devices ?? []
  const visible = devices.filter(device => (category === 'Overview' || group(device) === category) &&
    (!status || device.status === status))
  const active = visible.find(device => device.name === selected) ?? visible[0]
  const needsHyperV = category === 'Compute' && !devices.some(device =>
    /hyper[ -]?v/i.test([device.name, ...device.checks.map(check => check.name)].join(' ')))
  return <div className="shell">
    <aside className="sidebar">
      <div className="identity"><span className="brand-icon"><Icon name="pulse" /></span><div>Home Lab<small>Infrastructure monitor</small></div></div>
      <nav aria-label="Infrastructure views">{categories.map(name => <button key={name} onClick={() => { setCategory(name); setStatus(null) }}
        aria-current={category === name ? 'page' : undefined}><Icon name={name} />{name}</button>)}</nav>
      <button className="theme" onClick={() => setDark(value => !value)}><Icon name={dark ? 'sun' : 'moon'} />{dark ? 'Light mode' : 'Dark mode'}</button>
    </aside>
    <main>
      <header className="top"><div><h1>{category === 'Overview' ? 'Infrastructure overview' : category}</h1>
        <p>Home lab health and performance</p></div>
        <button className="refresh" disabled={loading} onClick={() => { setLoading(true); setRevision(value => value + 1) }}>
          <Icon name="refresh" />{loading ? 'Refreshing…' : 'Refresh'}
        </button>
      </header>
      {error && <div className="notice error" role="alert">Unable to load current monitoring data.{overview && ' Showing the last loaded snapshot.'}</div>}
      <div className="stamps">
        <span>Latest snapshot <strong>{formatTime(overview?.recordedAt ?? null)}</strong></span>
        <span>Last successful monitoring check <strong>{formatTime(overview?.lastSuccessfulAt ?? null)}</strong></span>
      </div>
      {category === 'Overview' && <div className="summary" aria-label="Device status totals">
        {(Object.keys(labels) as Status[]).map(item => <button key={item} aria-pressed={status === item} onClick={() => setStatus(value => value === item ? null : item)}>
          <Badge status={item} /><strong>{overview?.recordedAt ? devices.filter(device => device.status === item).length : '—'}</strong>
        </button>)}
      </div>}
      {!overview && loading ? <div className="panel empty" role="status">Loading monitoring data…</div> : null}
      {overview && <>
        {!overview.recordedAt && <div className="notice" role="status">No monitoring runs have been recorded in PostgreSQL.</div>}
        {category !== 'Databases' && <>
          <section className="panel"><div className="panel-head">
            <div><h2>{category === 'Overview' ? 'Monitored devices' : `${category} devices`}</h2>
              <p>{visible.length} {visible.length === 1 ? 'device' : 'devices'}{status ? ` · ${labels[status]}` : ''}</p></div>
            {status && <button onClick={() => setStatus(null)}>Clear filter</button>}
          </div>
          {needsHyperV && <div className="notice inline">Hyper-V host check data is unavailable. Existing Ubuntu VM results appear below when recorded.</div>}
          <DeviceTable devices={visible} selected={active?.name ?? ''} onSelect={setSelected} />
          </section>
          {active && <><History device={active} revision={revision} /><Details device={active} /></>}
        </>}
        {(category === 'Overview' || category === 'Databases') && <Databases devices={devices} />}
      </>}
    </main>
  </div>
}

createRoot(document.getElementById('root')!).render(<App />)
