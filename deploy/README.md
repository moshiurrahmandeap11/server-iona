# Deployment Checklist — `server-iona` (VPS + systemd)

এই গাইডটি Ubuntu VPS-এ `api.iona.bd` চালু করার জন্য সংক্ষিপ্ত চেকলিস্ট (English + বাংলা)।

## 1. Environment & Private DB URI
- VPS-এ `/opt/server-iona/.env` তৈরি করুন (permission `chmod 600 /opt/server-iona/.env`)।
- **Database:** VPS-এর ভেতরে সবসময় **private URI** ব্যবহার করুন:
  - `DATABASE_URL=postgresql+asyncpg://ionadb_user:<PASSWORD>@127.0.0.1:5433/ionadb`
- **Redis:** `REDIS_URL=redis://127.0.0.1:6379/0`
- **Security:** `APP_ENV=production`, `COOKIE_DOMAIN=.iona.bd`, `COOKIE_SECURE=true`, এবং কমপক্ষে ৩২ অক্ষরের র‍্যান্ডম `JWT_SECRET` সেট করুন।
- নিশ্চিত করুন PostgreSQL port `5433` public internet-এ firewall দিয়ে বন্ধ আছে এবং `pg_hba.conf` এ `trust` এর বদলে `scram-sha-256`/`peer` চালু আছে।

## 2. Install & Migrate
```bash
cd /opt/server-iona
uv sync --frozen --no-dev
uv run alembic upgrade head
uv run python scripts/seed_rbac.py
uv run python scripts/seed_shipping_zones.py
uv run python scripts/create_superadmin.py
```

## 3. systemd Services
```bash
sudo cp deploy/server-iona-api.service /etc/systemd/system/
sudo cp deploy/server-iona-worker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now server-iona-api server-iona-worker
sudo systemctl status server-iona-api server-iona-worker
```

লগ দেখার জন্য:
```bash
journalctl -u server-iona-api -f
journalctl -u server-iona-worker -f
```

## 4. Nginx & SSL (`api.iona.bd`)
- `deploy/nginx-api.iona.bd.conf` ফাইলটি `/etc/nginx/sites-available/` এ কপি করে `acme.sh` বা `certbot` দিয়ে SSL সেটআপ করুন।
- নিশ্চিত করুন SSE রুটগুলোতে (`/api/v1/chat/`, `/api/v1/admin/chat/`, `/api/v1/support/`, `/api/v1/admin/support/`) **`proxy_buffering off;`** ও **`X-Accel-Buffering: no`** চালু আছে।
```bash
sudo nginx -t && sudo systemctl reload nginx
```

## 5. Daily Backup (`pg_dump` port 5433)
- `~/.pgpass` এ credentials রাখুন (script-এ কখনো পাসওয়ার্ড হার্ডকোড করবেন না)।
- `chmod +x /opt/server-iona/deploy/backup_ionadb.sh`
- Cron যোগ করুন:
```cron
30 2 * * * /opt/server-iona/deploy/backup_ionadb.sh >> /var/log/ionadb-backup.log 2>&1
```

## 6. Post-Deploy Smoke Check
- `curl -sS https://api.iona.bd/health`
- `curl -sS https://api.iona.bd/ready` (DB + Redis উভয়ই `ok` দেখাবে)
- নোট: যাচাই না হওয়া bKash পেমেন্টের জন্য **কোনো auto-cancel cron নেই**।
