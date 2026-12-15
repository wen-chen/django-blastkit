# Deployment

This page assumes a Linux server running your Django site with gunicorn and systemd. The
same ideas apply to other setups.

## 1. Job backend

Use the `worker` backend (the default) in production. Searches are stored as jobs in your
database and run by a separate process, so they are not limited by the web server's
request timeout and results keep a stable URL.

```python
BLASTKIT = {
    # ...
    "JOB_BACKEND": "worker",
    "TIMEOUT": 600,
    "THREADS": 2,
}
```

## 2. Static files

blastkit ships CSS and JavaScript. Make sure `STATIC_ROOT` is set and run:

```bash
python manage.py collectstatic --noinput
```

Run it again after every blastkit upgrade.

### Browser caching

The result page scripts are ES modules that import each other (`blastkit.js` loads
`viz/page.js`, which imports `viz/data.js`, ...). If your web server lets browsers cache
static files, use file names with content hashes, so an upgrade never mixes new and
cached old files. Django rewrites module imports to the hashed names when
`support_js_module_import_aggregation` is on (Django 4.2 and later):

```python
# yoursite/storage.py
from django.contrib.staticfiles.storage import ManifestStaticFilesStorage


class StaticStorage(ManifestStaticFilesStorage):
    support_js_module_import_aggregation = True
```

```python
# settings.py
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "yoursite.storage.StaticStorage"},
}
```

With plain `ManifestStaticFilesStorage` only `blastkit.js` gets a hashed name and the
modules it imports do not, so cached copies of them can outlive an upgrade. Without
hashed names, keep the cache time of `/static/` short.

## 3. Worker service

Create `/etc/systemd/system/mysite-blastkit.service`:

```ini
[Unit]
Description=BLAST worker for mysite (django-blastkit)
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/srv/mysite
EnvironmentFile=-/srv/mysite/.env
ExecStart=/srv/mysite/.venv/bin/python manage.py blastkit_worker
KillSignal=SIGTERM
KillMode=mixed
TimeoutStopSec=660
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now mysite-blastkit
journalctl -u mysite-blastkit -f
```

- `KillMode=mixed` sends SIGTERM only to the worker, which then finishes the current
  search before exiting. With systemd's default, the running BLAST process would be
  killed too and the search would fail.
- `TimeoutStopSec` should be longer than `BLASTKIT["TIMEOUT"]`.
- The user running the worker must be able to read the BLAST databases and write to
  `JOB_DIR`; the web server user must be able to read `JOB_DIR`.

Each worker runs one search at a time. To run several searches in parallel, start more
workers, for example with a template unit `mysite-blastkit@.service` and
`systemctl enable --now mysite-blastkit@{1..3}`.

If a worker is stopped abruptly while a search is running, the next worker that starts
marks that search as failed ("interrupted").

## 4. Cleaning up old results

Delete jobs older than `RESULT_RETENTION_DAYS` once a day, with cron:

```cron
0 4 * * * cd /srv/mysite && .venv/bin/python manage.py blastkit_cleanup
```

`blastkit_cleanup --dry-run -v 2` lists what would be deleted. If your databases have a
`hit_annotator` and its data changed, `blastkit_cleanup --refresh-views` also prepares
the remaining results again, so they show the new values.

## 5. Checking the setup

```bash
python manage.py check --deploy
python manage.py blastkit_checkdb /path/to/blastdb/name
```

Failed searches appear in the Django admin under "BLAST jobs", with the full command and
BLAST+ error output.

## Behind a reverse proxy

blastkit limits how many searches each client may submit (see
[Rate limits](settings.md#rate-limits)). Behind nginx or Apache, `REMOTE_ADDR` is the
proxy's address, so all users would share one limit. Pass the client's address in a
header and tell blastkit which one:

```nginx
location / {
    proxy_set_header X-Real-IP $remote_addr;
    proxy_pass http://127.0.0.1:8000;
}
```

```python
BLASTKIT = {..., "CLIENT_IP_HEADER": "HTTP_X_REAL_IP"}
```

`X-Real-IP` set this way always holds one address, the one nginx sees. With
`X-Forwarded-For`, blastkit uses the last address, the one your proxy added; the ones
before it come from the client and could be anything.

## Updating a database

Rebuild the database with `makeblastdb` under the same path. Existing results stay
viewable; downloads in TSV, XML or text format of searches made before the rebuild are no
longer possible (blastkit detects that the files changed) and users are asked to run the
search again. The JSON download always works.

## Privacy note

blastkit sets `BLAST_USAGE_REPORT=false` for every BLAST+ process, so BLAST+ does not send
usage reports to NCBI.

blastkit does not store the IP addresses of users; for the rate limits each search keeps a
keyed hash of the address (see [Rate limits](settings.md#rate-limits)).
