# Running Cohort on a server

One Linux server runs everything with Docker Compose (`deploy/docker-compose.yml`). Cohort has not been deployed for real use yet; read "Before real students use it" first.

| Service | What it does |
|---|---|
| `web` | Caddy: HTTPS, the built web app, and `/api` passed on to the backend. The only service reachable from outside |
| `backend` | The API, the scheduler and the face engine, in one process |
| `db` | PostgreSQL 17 |
| `setup` | Creates or upgrades the database at every start, then ends |
| `backup` | A backup of the database and the uploaded files every night after 02:00 (`BACKUP_HOUR`) and a restore test every week |

## What you need
- A 64-bit Linux server (x86-64) with Docker Engine 25 or newer and the Compose plugin. Start with 4 CPU cores, 8 GB of memory and 50 GB of disk; this is an estimate, not a measured size.
- A public name, such as `cohort.example.edu`, whose DNS points to the server.
- Ports 80 and 443 open to the internet, so that Caddy can get its certificate. Nothing else needs to be open except SSH.

HTTPS is required: browsers only give a website the camera over HTTPS.

## Install
```bash
git clone <repository> cohort && cd cohort/deploy
./init.sh cohort.example.edu        # writes .env with new secrets
docker compose up -d --build
docker compose exec backend python -m app.cli create-admin --email you@example.edu --name "Your Name"
```
The first start downloads the face models (about 300 MB), so it can take some minutes. `docker compose ps` shows `backend` as healthy when it is ready.

**Copy `deploy/.env` to a safe place.** The database password and `SECRET_KEY` are not in the backups.

Optional settings go in `deploy/.env`, one per line, then `docker compose up -d`: the email settings and others from [architecture.md → Configuration](architecture.md#configuration-backendenv-settings), and `BACKUP_PATH` (folder on the server for backups, default `deploy/backups`), `HTTP_PORT` and `HTTPS_PORT`.

## Update
```bash
docker compose exec backup python -m app.cli backup     # go back to this if the update goes wrong
git pull
docker compose up -d --build
```
Cohort is unavailable for about a minute. An update can change the database so that the old version no longer works with it; to go back, check out the old version and restore the backup.

## Backups
- Everything is in `BACKUP_PATH`, readable by root only: a `.dump` of the database for each night, and one `cohort-files` folder with a copy of every uploaded file (course materials, assignments, applicants' documents). It needs about as much space as the uploads themselves. They contain personal data, face data and password hashes.
- **Copy the whole folder to another machine every day**, for example with `rclone` or `rsync` from root's crontab. A backup on the same server is lost together with it.
- `restore` also puts missing uploaded files back into the `cohort_uploads` volume, without replacing any. Keep `cohort-files` next to the dump, or people get "This file is missing on the server".

**Restore:**
```bash
docker compose stop backend web
docker compose run --rm backup python -m app.cli restore --file /backups/<file> --into cohort_restored
docker compose exec db psql -U cohort -d postgres -c 'ALTER DATABASE cohort RENAME TO cohort_old' -c 'ALTER DATABASE cohort_restored RENAME TO cohort'
docker compose up -d
```
Delete `cohort_old` once everything is right. On a new server, install Cohort first with the saved `.env`, then do the same.

## Monitoring
Point an outside monitor (UptimeRobot, Better Stack, Uptime Kuma on another machine, …) at `https://<name>/api/health` every few minutes and let it alert you when the answer isn't 200. A monitor on the same server can't tell you that the server is down.

The answer is `{"status": "ok" | "failing", "checks": {…}}`:

| Check | `failing`, `late` or `failed` means | Look at |
|---|---|---|
| `database` | It didn't answer within 5 seconds | `docker compose logs db` |
| `scheduler` | No run finished for 30 minutes: classes and automatic absences are not processed | `docker compose logs backend` |
| `backup` | `late`: the newest backup is over 30 hours old. `failed`: the last backup or restore test failed. `files_missing`: the backup was made, but uploaded files the database refers to are missing or damaged; the log names one, and `test-backup` lists the first ten | `docker compose logs backup` |

Also let the monitor warn about the certificate's expiry, and watch the free disk space of the server. Logs are kept up to 50 MB per service.

## Security
- Only Caddy is reachable from outside; the database and the backend publish no port. Docker opens published ports past `ufw`, so don't add `ports:` to other services.
- The backend runs without root rights. Only `backup` runs as root, so that its files are private.
- The login limit counts attempts per visitor address, which Caddy passes on. If you put another proxy (such as Cloudflare) in front, set Caddy's `trusted_proxies`, or everyone shares one address.

## Campus network check (optional)
Settings → Face verification → Campus network lets students check in only from the university's internet. Ask the IT department for the campus's public addresses (IPv6 too, if they use it), or open the page on the campus Wi-Fi and press "Add this network". Then check in once from the Wi-Fi and once from mobile data. If the page shows a private address although the server is outside the campus, visitors' real addresses aren't arriving: fix the proxy first (see Security).

## Before real students use it
- **Face model licence:** `buffalo_l` is for non-commercial research only ([known-issues.md](known-issues.md#face-verification)).
- **Email:** test it with a real provider, or students must ask an admin for every forgotten password.
- **Load:** check-in speed depends on the CPU. A 16-core laptop does about 2 check-ins per second, so 60 students at once wait up to 30 seconds; expect fewer cores to take proportionally longer. Measure your server with `backend/scripts/loadtest/face_checkins.py`.
- **Privacy:** get consent for face data and follow the university's rules and the law.
