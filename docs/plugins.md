# Plugin guide

There are three ways to add your own data. Pick the first one that fits.

| You want | Use | Runs where |
|---|---|---|
| A list of things with a status, written by a host script or cron job | [Custom cards](../README.md#custom-cards) | On the host |
| A card, with optional charts, from a program in any language | Exec plugin | Inside the container |
| A new kind of data with its own API | Python plugin | Inside the API process |

## Exec plugins

The dashboard runs your program on a schedule and reads one JSON document from its standard output.

1. Put the program in `/var/lib/homelab-dashboard/plugins` (move it with `DASHBOARD_PLUGINS_DIR` in `.env`). It is mounted read-only at `/plugins`. The container runs as uid 10001, so the file must be readable and executable for that user.
2. Add it to `dashboard.yaml` and restart the dashboard:

```yaml
exec_plugins:
  - name: mail-queue
    command: [/plugins/mail-queue.py]
    every_seconds: 60
    timeout_seconds: 10
    metrics: [waiting]
```

3. Print a document in the custom card format. `metrics` is optional:

```python
#!/usr/bin/env python3
import json
import time

waiting = 4
print(json.dumps({
    "version": 1,
    "title": "Mail queue",
    "generated_at": time.time(),
    "items": [{"name": "outbox", "status": "ok" if waiting < 50 else "warning", "detail": f"{waiting} waiting"}],
    "metrics": {"waiting": waiting},
}))
```

Each name under `metrics` in the settings becomes the series `exec.<plugin>.<metric>`. It gets the same history as the host metrics, its own chart on the page, and can be used in an alert rule:

```yaml
alerts:
  rules:
    - {key: mail_stuck, series: exec.mail-queue.waiting, op: ">", value: 50, severity: warning, message: "{value} mails waiting"}
```

`alerts.rules` replaces the default rules, so copy the defaults you want to keep.

Rules:

- Plugin and metric names match `[a-z0-9_-]{1,40}`. At most 20 plugins and 10 metrics each.
- `command` is a list and runs without a shell. The image has Python 3.13, bash and Node.js.
- Only `PATH`, `TZ` and `LANG` are passed to the program.
- Output is limited to 256 KB. Standard error is discarded.
- A program that runs longer than `timeout_seconds` is killed together with its child processes, except a child that moves itself to a new session.
- A non-zero exit code, bad JSON or a bad metric shows as a skipped card with the reason. The last good card stays and turns stale.

An exec plugin runs with the same rights as the dashboard: it can read the database, the mounted secrets and the Docker sockets that are mounted. Only run programs you trust.

## Python plugins

A plugin is a class with four members (`server/dashboard/plugins/base.py`):

```python
class Plugin(Protocol):
    name: str
    every_seconds: int
    card: CardSpec

    def collect(self, now: float) -> list[Point]: ...
```

- `collect` runs in a worker thread every `every_seconds`. Return `Point(series, timestamp, value)` rows. They are stored, rolled up and streamed to open pages.
- `card.series` lists the series that the page loads on start.
- An exception is logged and the next run goes on as planned.

Register the class in `build_plugins` in `server/dashboard/plugins/__init__.py`, then enable it by name under `plugins` in `dashboard.yaml`. `server/dashboard/plugins/server.py` is a complete example, and `server/tests/test_server_plugin.py` shows how to test one against files in a folder.
