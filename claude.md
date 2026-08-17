# claude.md — Project Save File & Memory

> This file is my persistent project memory for porting **Exact Hour** from the
> Arduino beta to the Raspberry Pi Zero 2 W. I update it as the project evolves.

---

## 1. Project Context (what the source files are)

I was given three source files. They are **not** three versions of the same thing —
they play different roles:

| File | Role | What I take from it |
|------|------|---------------------|
| `beta_v1.ino` | **THE BETA LOGIC** (source of truth) | The full countdown-timer behaviour I must reproduce in Python. |
| `README.md` | **Conceptual design / product vision** ("Exact Hour") | The *why* and the long-term direction (modes, single big button, voice). |
| `reference.txt` | **Hardware + library reference** (a sibling project, "DotNote") | The proven Raspberry Pi recipe: `luma.led_matrix`, `spi(...)`, `gpiozero`, and the MAX7219 wiring. |

**Key insight:** the README describes an *aspirational* single-button, count-up
product. The `.ino` beta is a *working* 3-button **countdown** timer. The task says
"retain all core functionalities **from the beta**", so the **`.ino` is the source of
truth** for this port. The README vision (count-up Focus mode, single button, voice)
is captured under "Future Work" — not built now.

---

## 2. Target Hardware

- **Compute:** Raspberry Pi Zero 2 W (Raspberry Pi OS, SPI enabled).
- **Display:** MAX7219 dot-matrix, **4 × 8×8 blocks = 32×8 pixels** (FC16 module).
- **Input:** 3 momentary push buttons (UP / DOWN / START), wired button→GND using the
  Pi's internal pull-ups (no external resistors — same as the beta's `INPUT_PULLUP`).

### Pinout (BCM numbering)
| Function | Pi GPIO | Physical pin |
|----------|---------|--------------|
| Display DIN (MOSI) | GPIO10 | 19 |
| Display CLK (SCLK) | GPIO11 | 23 |
| Display CS  (CE0)  | GPIO8  | 24 |
| Display VCC | 5V | 2 / 4 |
| Display GND | GND | 6 |
| Button UP    | GPIO5  | 29 |
| Button DOWN  | GPIO6  | 31 |
| Button START | GPIO13 | 33 |

---

## 3. Core Functionalities Extracted From the Beta (MUST keep)

These are the behaviours I lifted from `beta_v1.ino`. The Python port keeps **all** of them:

1. **State machine:** `IDLE → RUNNING → PAUSED → FINISHED` (+ reset back to IDLE).
2. **Buttons:**
   - UP / DOWN: tap = ±1 min; **hold = accelerating fast-scroll** with 3 tiers
     (≥0.4 s → ±1/150 ms, ≥1 s → ±5/150 ms, ≥3 s → ±10/120 ms).
   - START: Start / Pause / Resume / Reset (acts on release, like the beta).
   - UP+DOWN pressed together = no-op (mutual exclusion).
   - Adjusting is **locked while RUNNING** (must pause first); allowed in IDLE/PAUSED.
3. **Always-static display** (never scrolls), two formats:
   - `≥ 60 min` → `"H:MM:SS"` (compressed so it fits in 32 px)
   - `< 60 min` → `"MM:SS"` (centred)
4. **Intensity-based blink — display is never fully dark:**
   - NORMAL=5, DIM=2, PAUSED=3, PULSE=9 (0–15 scale, same as beta).
   - Asymmetric: long bright phase, short dim phase.
   - IDLE gently dims; RUNNING stays steady (the ticking seconds are the liveness cue);
     PAUSED does a slow low blink; FINISHED blinks "BITTI".
5. **Animations / cues** (minimalist):
   - Boot fade-in (0 → NORMAL).
   - Start/Resume = brightness **pulse up** ("go").
   - Pause = instant **dim drop** to PAUSED level.
   - Sub-minute crossing (60 min → <60 min) fires a one-time cue.
   - FINISHED = "BITTI" (Turkish for *finished*) fades in then blinks.
6. **Drift-free 1-second tick** (anchor += 1 s, not "sleep(1)").
7. **Limits / defaults:** start 5:00, ceiling `MAX_MINUTES = 270` (4 h 30 m), floor 0.

---

## 4. Architecture (Python port)

Single clean script: `main.py`. No frameworks, no metaprogramming — just a small
config block, a tiny bitmap font, and two classes.

```
main.py
├── CONFIG constants            # pins, brightness, timing, limits (mirrors beta #defines)
├── GLYPHS                      # tiny 7-px-tall bitmap font (0-9, ':', B, I, T)
├── class HoldButton            # wraps gpiozero.Button; adds tap + accelerating hold
│     ├── tapped()              #   START: fire once on release (= beta readTap)
│     └── poll()                #   UP/DOWN: tap + 3-tier accelerating repeat (= beta readButton)
├── class ExactHour             # the timer itself (state + display + behaviour)
│     ├── render() / show_time()/ show_bitti()
│     ├── set_intensity()       # maps beta's 0-15 onto luma contrast (level*16)
│     ├── start_pulse()/handle_pulse()   # non-blocking brightness pulse
│     ├── reset_blink()/handle_blink()   # the never-dark blink engine
│     ├── adjust()              # UP/DOWN logic + RUNNING lock
│     ├── on_start_tap()        # START state transitions
│     ├── tick()                # drift-free countdown + finish + sub-minute cue
│     └── run()                 # the main loop (mirrors Arduino loop())
└── main()                      # build device + buttons, run()
```

### Arduino → Python mapping
| Beta (Arduino / MD_Parola) | Python (Pi) |
|----------------------------|-------------|
| `MD_Parola` / `MD_MAX72xx` / `SPI.h` | `luma.led_matrix` (`max7219`) + `luma.core.interface.serial.spi` |
| `display.setIntensity(0-15)` | `device.contrast(level * 16)` (luma keeps the top 4 bits) |
| `display.print(...)` static | `luma.core.render.canvas` + custom `render()` (bitmap font) |
| `PA_OPENING / PA_WIPE / PA_MESH` | brightness **fade / pulse** cues (kept the *intent*, dropped Parola's effect engine) |
| `digitalRead` + `INPUT_PULLUP` | `gpiozero.Button(pull_up=True, bounce_time=...)` |
| `millis()` | `time.monotonic()` |
| manual debounce in `readButton` | `gpiozero` `bounce_time` handles debounce |

### Deliberate simplifications (documented on purpose)
- **Fonts:** the beta leans on MD_Parola's built-in font + `setCharSpacing`. luma's
  proportional fonts make exact width control fiddly, and `"H:MM:SS"` is right at the
  32 px edge. So I ship a **tiny self-contained 4-px-wide bitmap font** — pixel-perfect,
  guaranteed to fit, and dead simple to read (rows of `#` / `.`). No reliance on luma
  font internals.
- **Animations:** Parola's `PA_*` text effects don't exist in luma. I reproduce the
  *experience* (a clear but understated transition) with brightness fades/pulses, which
  are trivial and beginner-readable. The state machine and timing are 1:1 with the beta.
- **Colon blink:** the beta exposes a colon→space swap but never actually calls it; its
  real liveness signal is intensity. I keep the colon solid and blink via intensity,
  matching the beta's *actual* behaviour.

---

## 5. Roadmap / Status

- [x] **Step 1 — Ingest & understand** the `.ino`, `.md`, `.txt`.
- [x] **Step 2 — Initialise this `claude.md`** (roadmap + core functions + architecture).
- [x] **Step 3 — Write `main.py`** (full beta behaviour on luma + gpiozero) and self-review
      for SPI/MAX7219/import/memory issues.
- [x] **Step 4 — Write `basic_installation.md`** (flash, enable SPI, install libs, wiring, run).

### Self-review checklist applied to `main.py`
- [x] Intensity mapped correctly (0–15 → `contrast(level*16)`; 15→240, within 0–255).
- [x] Display redrawn **only on content change** (≤ 1×/sec), not every loop → no SPI spam, no image churn.
- [x] Blink/pause dimming done via `contrast()` (intensity register), no redraw needed.
- [x] All imports present: `time`, `luma.led_matrix.device.max7219`,
      `luma.core.interface.serial.spi/noop`, `luma.core.render.canvas`, `gpiozero.Button`.
- [x] Pull-ups + `bounce_time` set on buttons (no external resistors, debounced).
- [x] Drift-free tick via `monotonic` anchor; small `LOOP_SLEEP` keeps CPU idle.
- [x] Clean shutdown: `device.clear()` in `finally` on Ctrl-C.
- [x] No globals soup / no metaprogramming; everything commented for a beginner.

---

## 6. Future Work (from the README vision — NOT in this port)

- **Continuous Focus Mode** (count-up elapsed time).
- **Single large button** interaction model (short = start/pause, long = reset, double = switch mode).
- **Session logging** to local storage + export.
- **Voice module** (offline wake word + simple commands).
- Optional **RTC / NTP** for wall-clock features.

---

## 7. Text-First AI Command Layer (`assistant.py`) - DEFERRED TO RELEASE 2

The text/voice AI assistant is **not part of Release 1** (clock + phone app).
Its files (`assistant.py`, the SmolLM2 model under `models/`, and `setup_ai_pi.sh`)
were removed from the main branch to keep the repo lean, and are preserved on the
**`release-2-ai`** branch. The original design notes (hybrid rule + SmolLM2 parser,
RAM budget, swap-in path) live in that branch's copy of this file. See `## 6.
Future Work` for the product vision this layer fulfils.
---

## 8. Local-Network Remote Control + Android App

### What it is

The clock can now be driven from a phone on the **same Wi-Fi network** — the
README's "companion" direction, done the simplest robust way: a tiny HTTP+JSON
server on the Pi and a minimalist native Android app that talks to it.

### Thread-safety model (the important bit)

The timer and the MAX7219 are touched by **exactly one thread** — the main loop.
The HTTP server runs in its own daemon thread and must never call timer/display
methods directly (two threads on the SPI bus = corruption). So:

```
phone --HTTP--> HTTP thread --enqueue Command--> CommandBus
main loop --drains, applies on ITS thread, publishes a status snapshot-->
HTTP thread --reads snapshot--> JSON reply
```

`remote_control.pump(timer, control)` is called once per main-loop iteration: it
drains queued commands, applies each via `apply_command()`, hands the fresh
status back to the waiting request, and publishes the latest snapshot for
`GET /api/status`. The HTTP side only ever enqueues + reads an immutable dict.

### Files added / changed

- `remote_control.py` — **NEW.** Stdlib-only (`http.server`, `json`, `queue`,
  `threading`, `socket`) so it has ZERO hardware deps and is unit-testable on a PC.
  Holds `RemoteControl` (queue + snapshot + server), `Command`, `apply_command()`,
  `pump()`, and `local_ip()`.
- `test_remote_control.py` — **NEW.** Spins up the real server against a
  `FakeTimer` and asserts the whole API. **31/31 pass** with `py dev/test_remote_control.py`
  (runnable on the PC — this is the part validated without hardware).
- `main.py` — **CHANGED, additively + guarded.** New `cmd_*` methods + `status_dict()`
  on `ExactHour` (thin wrappers over the existing button logic, so app and buttons
  behave identically). `ENABLE_REMOTE`/`REMOTE_PORT` config; server started in
  `main()` inside a try/except; `pump()` called in `run()`. If the import or bind
  fails, or `ENABLE_REMOTE=False`, it runs hardware-only exactly as before.
- `android-app/` — **NEW folder.** Native Kotlin + Jetpack Compose app.

### The API (clock side)

`GET /api/status` · `POST /api/toggle|reset` · `POST /api/adjust {delta}` ·
`POST /api/set {minutes,seconds}`. Adjust/set obey the same "locked while RUNNING"
rule as the buttons. Status JSON:
`{state, minutes, seconds, remaining_seconds, display, max_minutes, name}`.

### Android app (`android-app/`)

- **Stack:** Kotlin 2.0.21 · AGP 8.13.2 · Gradle 8.13 · Compose BOM 2024.09.00 ·
  minSdk 26 / targetSdk 34. Networking via `HttpURLConnection` + bundled `org.json`
  (no Retrofit/OkHttp) and coroutines on `Dispatchers.IO`.
- **UI:** minimalist dark "instrument" — near-black, one amber accent (echoes the
  LED), monospace readout. Big context button (START/PAUSE/RESUME/NEW), presets
  (5/15/25/45), ± steppers (disabled while running), RESET, and a tappable
  connection pill that opens an IP/port dialog. IP/port persisted in SharedPreferences.
- **Permissions:** `INTERNET` + `usesCleartextTraffic="true"` (LAN HTTP, no TLS).
- **Build caveat:** open `android-app/` in Android Studio (it provisions Gradle +
  SDK). The binary `gradle-wrapper.jar` is intentionally not committed (can't ship
  as text); for CLI builds run `gradle wrapper --gradle-version 8.13` once.

### Status

- [x] `remote_control.py` + `test_remote_control.py` written; **31/31 tests pass** on PC.
- [x] `main.py` wired up (guarded, additive); `py_compile` clean.
- [x] Android app written; XML validated, code reviewed (no SDK on this machine to
      produce an APK — builds in Android Studio).
- [ ] Run `main.py` on the real Pi and confirm the phone controls it over Wi-Fi.
- [ ] Build/install the APK from Android Studio and test against the live clock.

---

## 9. Voice Assistant Layer — REMOVED (was `voice/` on the Pi + `pc_brain/` on the PC)

A voice front-end (Pi-side Vosk STT, PC-side Ollama router, swappable
home/timer action backends, triggered by double-pressing START) was built and
working (M1/M2/M4 milestones passed their test suites). It has been **removed
from the working tree** to keep the project scoped to Release 1: clock +
Android app + the fixed 6-endpoint remote-control API (`/api/status`,
`/api/toggle`, `/api/start`, `/api/pause`, `/api/resume`, `/api/reset`,
`/api/adjust`, `/api/set`) — no more, no less. `main.py` no longer imports
`voice`, has no `ENABLE_VOICE`/`BRAIN_URL`/double-press logic, and START is a
plain single tap again, same as `git log` commit `9452b7e` before voice landed.

The code isn't gone — it's recoverable from git history (commit `284e644`,
"Add voice assistant...", and everything after it up to the removal) if voice
is revisited later. See `## 6. Future Work` for the product vision this layer
fulfils.

---

## 10. Automations (`automations.py` + `automations/`)

### What it is

An **automation is a sequence of countdowns** — Pomodoro is "25 min, then 5 min,
×4". That is the entire vocabulary, because it is everything a countdown clock
can actually do. Each one is a `.json` **preset** in `automations/`.

### Why presets and not uploaded code (the important bit)

The plan is for the phone app to hold a small LLM that turns *"help me focus for
two hours"* into an automation. Small models get things wrong, so they are never
allowed to write code or invent behaviour. All a model may do is:

```
pick a template id   +   fill in its numbers
```

Presets are **data, never code** — the clock reads numbers out of a template it
already trusts and executes nothing it was sent. Every request is validated
against the preset's own `min`/`max`, and a refusal comes back as a sentence
worth showing the user (or feeding back to the model for a retry). Only I add or
remove presets; the app just syncs the folder up to the clock.

### Files

- `automations.py` — **NEW.** Stdlib-only (no hardware deps, same rule as
  `remote_control.py`). `check_template()` validates; `Automations` holds the
  library (`reload`/`catalog`/`save`) and the runner (`run`/`stop`/`tick`/`status`).
- `automations/*.json` — the presets: `timer`, `pomodoro`, `intervals`,
  `reminder`, `stretch`. `automations/README.md` documents the format, the API,
  and the **exact LLM prompt contract** the app should use.
- A step may carry optional `text`, shown for ~2 s as the step starts (Pomodoro
  says WORK / BREAK; `stretch` names each move). A step with no `text` clears
  the display, so every step begins from a known screen.
- `dev/test_automations.py` — **NEW.** Runner + validation + HTTP, no hardware.
  **61/61 pass.** `dev/demo_server.py` serves the automations too, so the app's
  chat can be built against a real ticking clock with no Pi.

### How it runs (threading is unchanged)

`Automations.tick(timer)` is called once per main-loop iteration, on the **main
thread**, right after `self.tick()`. It watches the timer's own state machine:
on `FINISHED` it holds for `STEP_GAP_S` (2 s, so "BITTI" is actually seen), then
resets → sets → starts the next step. The last step just leaves BITTI up. If the
timer goes `IDLE` mid-sequence the automation cancels — pressing **RESET** is the
manual escape hatch; pause/resume simply makes it wait. Run/stop/upload arrive
through the **same command bus** as everything else (`pump(timer, control,
automations)`), so the HTTP thread still never touches the timer.

### API added

`GET /api/automations` (the preset menu) · `POST /api/automations/run
{template, params}` · `/stop` · `/upload {template json}`. They 404 unless an
`Automations` was passed to `start_server()`. `GET /api/status` gains one field:

```json
"automation": {"running": true, "name": "Pomodoro", "label": "Work",
               "step": 3, "steps": 8, "error": null}   // null when idle
```

### Status

- [x] Runner, validation, presets, API, tests — **61/61** pass on PC.
- [x] End-to-end on `dev/demo_server.py`: a 4-step interval automation walks
      Work 1/4 → Rest 2/4 → Work 3/4 → Rest 4/4 → BITTI on a live clock.
- [ ] Run on the real Pi.
- [ ] App side: LLM chat that picks a preset (see `automations/README.md`).

---

## 11. Text on the display (`text_display.py`)

### What it is

The clock can show **any text**, not just digits — still or scrolling. This is
what makes automation announcements (WORK / BREAK / NECK) possible, and it is
exposed on its own as `POST /api/text`.

### Files

- `text_display.py` — **NEW.** Stdlib-only, zero hardware deps. Owns **the font**
  (moved out of `main.py`, which lost ~110 lines) and the **scroller**. The
  digits and colon are byte-for-byte the ones the clock always used, so the time
  looks unchanged; A–Z, punctuation and Turkish folding (`İ`→`I`) are new.
  `Message.update(now)` returns just an **x offset** — no drawing — which is why
  scrolling is testable on a PC.
- `dev/test_text.py` — **NEW.** Renders the 32×7 display into a block of text and
  checks the glyphs and the scroll maths by looking at it. **34/34 pass.**
- `main.py` — `render()` split into `blit(pixels, x)` + centring; a message
  overlay (`show_message`/`handle_message`) added to the loop.

### The overlay model (why it can't break the clock)

A message sits **on top of** the timer: the countdown keeps running underneath
and the time reappears the instant the message is done. `show_time()` /
`show_bitti()` simply return while a message is up, and the blink engine holds
still so text stays at a steady brightness. So text can never disturb timing —
the worst it can do is hide the digits for a couple of seconds.

`POST /api/text {text, mode, speed, repeat, hold}` — `mode` is `static` /
`scroll` / `auto` (still if it fits in 32 px, else scroll). Every option is
**clamped, never rejected**: nonsense falls back to a default, because a
message that draws slightly wrong beats an error the user can't see. Empty text
clears. `GET /api/status` gains `"message"`.
