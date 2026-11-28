# Home Lab dashboard

The React, TypeScript and Vite dashboard polls FastAPI once a minute and uses the browser's timezone for timestamps. FastAPI reads the runs already written to PostgreSQL by the scheduled Python monitor.

## Sparse checkout by VM

From a separate clone on each VM, run only its command. To start from a fresh clone, use `git clone --no-checkout <repository-url> homelab-monitor` and enter the repository first.

```bash
# Monitoring VM
git sparse-checkout set --cone backend docs

# Database VM
git sparse-checkout set --no-cone /.gitignore /README.md /backend/schema.sql /frontend/README.md

# Web VM
git sparse-checkout set --cone api frontend deployment/web
```

After a fresh `--no-checkout` clone, run `git checkout HEAD` to populate the selected files. The web build contexts use only `api/` and `frontend/`. The database VM can keep managing its existing containers independently of this repository.

## Configure the existing PostgreSQL database

In `psql`, connected as an administrator to the existing monitoring database, provision a dedicated login with SELECT privileges. Replace `monitoring_db` with the database name. The password prompt keeps the password out of SQL history.

```sql
CREATE ROLE homelab_dashboard LOGIN;
\password homelab_dashboard
GRANT CONNECT ON DATABASE monitoring_db TO homelab_dashboard;
GRANT USAGE ON SCHEMA public TO homelab_dashboard;
GRANT SELECT ON public.monitoring_runs, public.monitoring_devices, public.monitoring_checks TO homelab_dashboard;
```

The dashboard uses the existing tables defined in `backend/schema.sql`. Skip schema setup if they already exist. Keep the monitor's writer DSN in its own environment. Use the reader's credentials in the web VM's `HOMELAB_POSTGRES_DSN`. The API opens read-only sessions in addition to the database role's SELECT-only grants. Allow PostgreSQL connections from the web VM on the database network.

## Preview synthetic data

Run `npm ci` and `npm run dev -- --mode demo` from this directory. The demo server generates example device status and 24-hour or 7-day history locally. To preview a production build with the same synthetic data, run `npm run build` followed by `npm run preview -- --mode demo`.

## Develop and build

Use Python 3.13 and Node.js 22.12 or later. From the repository root, with the reader's `HOMELAB_POSTGRES_DSN` exported in your shell:

```bash
python -m pip install -r api/requirements.txt
python -m uvicorn --app-dir api main:app --host 127.0.0.1 --port 8000
```

In a second terminal:

```bash
cd frontend
npm ci
npm run dev
```

Open the local URL printed by Vite. For another API address, set `DASHBOARD_API_PROXY` in the shell before starting Vite. This setting is read by Vite's server and is excluded from the browser bundle.

```bash
npm test
npm run build
npm run preview
```

The build runs TypeScript checks and writes `dist/`. Preview uses the same development API proxy. To run API tests, install `api/requirements-test.txt`, then run `python -m unittest discover -s tests` from `api/`.

## Deploy to a separate Ubuntu web VM

Replace the example hostname and subnet in `deployment/web/nginx/default.conf` before starting.

1. On the Ubuntu web VM, install Docker with Compose and the `htpasswd` command (`apache2-utils` on Ubuntu). Point your local DNS record for `dashboard.example` to the web VM. From the repository root:

   ```bash
   cd deployment/web
   install -m 600 .env.example .env
   mkdir -p secrets/tls
   htpasswd -cB secrets/.htpasswd dashboard
   ```

2. Place the certificate for `dashboard.example` and its private key at `secrets/tls/server.crt` and `secrets/tls/server.key`. The client browser must trust the issuing CA. Keep the key readable by the Nginx master and the password file readable by the Nginx worker inside the container. In `.env`, set `HOMELAB_POSTGRES_DSN` for the reader role using a PostgreSQL hostname or private IP reachable from the API container. Set `WEB_IP` to the web VM's private LAN IP. The environment file, certificates and password file are ignored by Git. Then run:

   ```bash
   docker compose config --quiet
   docker compose up -d --build
   docker compose exec web nginx -t
   docker compose ps
   ```

3. From `198.51.100.0/24`, open `https://dashboard.example`, sign in with the account created above, and check that `/api/health` reports `ok` and `/api/status` returns JSON. The hostname and CIDR in `deployment/web/nginx/default.conf` are placeholders. Replace `dashboard.example` with your local DNS name and `198.51.100.0/24` with your trusted client subnet before deploying. Use the same hostname in DNS and TLS.

Compose publishes only Nginx on host TCP 443. Nginx serves the compiled assets and proxies same-origin `/api/` requests to FastAPI on the private Docker network. FastAPI runs as an unprivileged user and connects to the existing PostgreSQL server on the database VM.

## API routes

| Method and path | Response |
| --- | --- |
| `GET /api/health` | Verifies PostgreSQL is reachable and the runs table is readable |
| `GET /api/devices` | Latest devices and their check outcomes |
| `GET /api/status` | Latest snapshot, last successful run and device readings |
| `GET /api/history?device=NAME&hours=24` | Device history for 24 or 168 hours |
| `GET /api/resources` | Current resource metrics, optionally filtered by `?device=NAME` |
| `POST /api/webhook` | Optional acknowledgement for a caller with a valid bearer token |

To enable the webhook, set a random `WEBHOOK_TOKEN` in the web VM's `.env`. Send an HTTPS POST from the allowed LAN with an `Authorization: Bearer <token>` header. The exact webhook route uses bearer authentication in place of Basic Auth and retains the LAN restriction. A valid request returns `204` and causes no database writes, subprocesses, or remote script execution. With a blank token the route returns `404`. The collector's existing Slack-style notification behavior uses its original settings.

## Interpret the data

- **Online**, **Warning**, and **Offline** come from stored check outcomes. Offline means at least one required check failed and can include a service failure on a reachable host. A snapshot without a usable check outcome is **Unavailable**.
- **Last successful monitoring check** is the most recent run for which the collector recorded at least one successful device. **Latest snapshot** also advances on runs where every device fails.
- The Compute view shows configured devices such as Ubuntu VMs and Hyper-V hosts. The existing monitor configuration needs a device or check named for Hyper-V before it can display a dedicated Hyper-V check result. The Network and Storage views recognize the existing Router, Omada and NAS checks by name.
- Database availability reflects the configured checks named PostgreSQL, MySQL and SQL Server. With TCP checks it represents port reachability.
- Missing resource values remain unavailable. NAS metrics are shown when available from the SNMP resource check. Omada reports device values and status as recorded by the controller.
- Select a device to view its checks and chart its stored outcomes or utilization over 24 hours or 7 days. The history endpoint returns up to 10,080 stored runs in the requested interval.
