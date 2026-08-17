# Exact Hour — Remote Control API

The clock runs a small HTTP+JSON server (`remote_control.py`) on the Raspberry
Pi so it can be driven from another device on the **same Wi-Fi network** (the
Android app, a browser, `curl`, etc). No auth, no TLS — LAN-only by design.

- Base URL: `http://<pi-ip>:8080` (port is `REMOTE_PORT` in `main.py`, default `8080`)
- All responses are JSON. CORS is wide open (`Access-Control-Allow-Origin: *`).
- `GET /` serves a built-in web remote (`web_remote.html`) if that file is
  present next to `remote_control.py`; otherwise `/` returns the same JSON as
  `/api/status`.
- Threading model: every request just enqueues a command or reads a snapshot —
  the actual timer/display logic only ever runs on the Pi's main loop. You
  don't need to know this to use the API, but it's why replies can lag by up
  to ~1 request cycle under heavy load (see `RemoteControl.submit(timeout=1.0)`
  in `remote_control.py`).

## Status

### `GET /api/status`
Returns the current status snapshot. No body.

```json
{
  "state": "IDLE | RUNNING | PAUSED | FINISHED",
  "minutes": 5,
  "seconds": 0,
  "remaining_seconds": 300,
  "display": "5:00",
  "max_minutes": 270,
  "name": "Exact Hour",
  "automation": null,
  "message": null
}
```

- `automation` is **`null`** whenever there is nothing to report — no automation
  running and no recent refusal. Clients must handle the null, not assume an
  object. While one is running (or has just been refused) it is:

```json
"automation": {
  "running": true,       // false when the field is only carrying an "error"
  "name": "Pomodoro",    // null when not running
  "label": "Work",       // current step's announcement, null when not running
  "step": 3,             // 1-based; 0 when not running
  "steps": 8,            // 0 when not running
  "error": null          // why a run was refused; expires ~30 s after it is set
}
```

- `message` is non-null while a `POST /api/text` overlay is showing.

## Timer control

All of these are `POST` with no required body unless noted. They return the
**fresh status snapshot** (same shape as `GET /api/status`) after applying the
command.

| Route | Effect |
|---|---|
| `POST /api/toggle` | Same behaviour as the physical START button: start → pause → resume → (from FINISHED) reset to a new countdown. |
| `POST /api/start` | Start the countdown (only takes effect from IDLE). |
| `POST /api/pause` | Pause a running countdown. |
| `POST /api/resume` | Resume a paused countdown. |
| `POST /api/reset` | Reset to the default idle time. |

### `POST /api/adjust`
Add (or subtract) minutes. **Locked while RUNNING** — only works in
IDLE/PAUSED, same rule as the physical UP/DOWN buttons.

```json
{ "delta": 5 }
```
`delta` can be negative. Result is clamped to `0..max_minutes` (270 by default).

### `POST /api/set`
Set an absolute time. **Locked while RUNNING** (IDLE/PAUSED only).

```json
{ "minutes": 25, "seconds": 0 }
```

## Text overlay

### `POST /api/text`
Show text on top of the clock for a bit; the countdown keeps running
underneath and the digits reappear when the message ends.

```json
{
  "text": "STRETCH",
  "mode": "auto",
  "speed": null,
  "repeat": null,
  "hold": null
}
```

- `mode`: `"static"` | `"scroll"` | `"auto"` (auto = static if it fits in 32px,
  else scroll).
- All fields are **clamped, never rejected** — bad values fall back to
  defaults instead of erroring.
- Empty/omitted `text` clears the current message immediately.

## Automations (Pomodoro-style presets)

Only active if the server was started with an `Automations` library
(`automations.py` + `automations/*.json`). If not, these four routes 404.

An **automation is just a sequence of countdowns** — e.g. Pomodoro = "25 min
work, 5 min break, ×4". The app never invents behaviour; it only picks a
preset by id and fills in numbers within that preset's own `min`/`max`.

### `GET /api/automations`
Returns the preset catalog.

```json
{ "templates": [ { "id": "pomodoro", "name": "Pomodoro", "params": { "...": "..." } }, ... ] }
```

### `POST /api/automations/run`
```json
{ "template": "pomodoro", "params": { "work_minutes": 25, "break_minutes": 5, "cycles": 4 } }
```
Starts the preset. Invalid `template`/`params` come back as a human-readable
error string in the status snapshot's `automation.error` — show it to the
user (or feed it back to an LLM for a retry), don't treat it as an HTTP error.

### `POST /api/automations/stop`
No body. Cancels the running automation and resets the clock.

### `POST /api/automations/upload`
```json
{ "id": "custom_one", "name": "Custom", "steps": [ { "minutes": 10, "text": "FOCUS" } ] }
```
Saves a new preset to the clock's `automations/` folder. Unlike the other
routes, this one's reply is **not** a status snapshot — it's a save-result
object (`automations.save()`'s return value), since "did my template save?"
isn't a question about the timer.

## Quick examples

```bash
# status
curl http://192.168.1.50:8080/api/status

# start
curl -X POST http://192.168.1.50:8080/api/toggle

# add 5 minutes (idle/paused only)
curl -X POST http://192.168.1.50:8080/api/adjust -d '{"delta": 5}'

# set to 25:00
curl -X POST http://192.168.1.50:8080/api/set -d '{"minutes": 25, "seconds": 0}'

# show text for a bit
curl -X POST http://192.168.1.50:8080/api/text -d '{"text": "HELLO", "mode": "scroll"}'

# run the pomodoro preset
curl -X POST http://192.168.1.50:8080/api/automations/run \
  -d '{"template": "pomodoro", "params": {"work_minutes": 25, "break_minutes": 5, "cycles": 4}}'
```

## Reference implementation & tests

- Server + routing: `remote_control.py`
- Automations engine: `automations.py`, presets in `automations/*.json`
- Text/scroll engine: `text_display.py`
- Tests (run on a PC, no Pi hardware needed): `dev/test_remote_control.py`,
  `dev/test_automations.py`, `dev/test_text.py`
- A demo server with no hardware dependency: `dev/demo_server.py`
