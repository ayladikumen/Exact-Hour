# Exact Hour

A countdown clock that lives on your desk instead of inside your phone.

Exact Hour is a Raspberry Pi driving a bright 8×32 LED matrix. It shows one thing —
how much time is left — in digits you can read from across the room. There are no
notifications, no feed, and nothing to scroll. You set it, you start it, and the
seconds tick down in front of you until it says **BITTI**.

> When time becomes tangible, behavior changes.

<img width="1536" height="1024" alt="ChatGPT Image 23 Şub 2026 23_04_33" src="https://github.com/user-attachments/assets/1abe8ad1-df36-4576-9ab5-1aebc3aca9d7" />

---

## Contents

- [What it actually is](#what-it-actually-is)
- [Quick start](#quick-start) — [parts](#1-parts) · [wiring](#2-wiring) · [install](#3-install) · [run](#4-run)
- [Controls](#controls)
- [Control it from your phone](#control-it-from-your-phone)
- [Automations](#automations)
- [Text on the display](#text-on-the-display)
- [What's in the repo](#whats-in-the-repo)
- [Working on it without a Pi](#working-on-it-without-a-pi)
- [Status](#status)

---

## What it actually is

| | |
|---|---|
| **Brain** | Raspberry Pi Zero 2 W, Raspberry Pi OS Lite |
| **Display** | MAX7219 dot matrix, 4 chained 8×8 blocks = **8×32 px** |
| **Input** | 3 push buttons — UP / DOWN / START |
| **Code** | Python 3, `luma.led_matrix` + `gpiozero`. Everything else is standard library |
| **Network** | An HTTP + JSON API on your own Wi-Fi, plus an Android app |

The countdown runs `IDLE → RUNNING → PAUSED → FINISHED`, ticks drift-free (the
anchor advances by exactly one second, it never sleeps for one), and shows
`MM:SS` under an hour or `H:MM:SS` over it. The display **never goes fully
dark** — it dims to signal state instead of blinking off, so the clock is always
readable.

It started as an Arduino sketch (`beta_v1.ino`, kept in the repo for reference)
and was ported to the Pi to gain a network, a phone app, and room to grow.

**Why hardware?** Software timers fail for one reason: they live inside the
distraction. A timer in a browser tab is one tab away from not being a timer.
This one is a physical object on your desk that is only ever a clock.

---

## Quick start

Short version below. The full walkthrough — flashing the SD card, enabling SPI,
systemd autostart, troubleshooting — is in **[`basic_installation.md`](basic_installation.md)**.

### 1. Parts

| Item | Notes |
|------|-------|
| Raspberry Pi Zero 2 W | 40-pin header soldered on |
| microSD card | 8 GB+ |
| MAX7219 display | 4 chained 8×8 modules (the blue "FC16" boards are typical) |
| 3 × momentary push buttons | UP, DOWN, START |
| Jumper wires | Female–female suit the FC16 headers |
| 5 V USB power supply | |

### 2. Wiring

Power the Pi **off** before wiring. No resistors needed — the code turns on the
Pi's internal pull-ups.

| MAX7219 | → Pi | BCM | Physical pin |
|---------|------|-----|--------------|
| `VCC` | 5 V | — | 2 |
| `GND` | Ground | — | 6 |
| `DIN` | MOSI | GPIO10 | 19 |
| `CS` | CE0 | GPIO8 | 24 |
| `CLK` | SCLK | GPIO11 | 23 |

| Button | BCM | Physical pin |
|--------|-----|--------------|
| `UP` | GPIO5 | 29 |
| `DOWN` | GPIO6 | 31 |
| `START` | GPIO13 | 33 |
| *other leg of every button* | → `GND` | 25 / 30 / 34 / 39 |

### 3. Install

SPI is off by default and the display needs it:

```bash
sudo raspi-config nonint do_spi 0 && sudo reboot
```

Then, back on the Pi:

```bash
sudo apt install -y python3-pip python3-venv python3-dev \
    libjpeg-dev zlib1g-dev libfreetype6-dev libopenjp2-7

cd ~
git clone https://github.com/ayladikumen/Exact-Hour.git
cd Exact-Hour

python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 4. Run

```bash
python main.py
```

The display fades in on `05:00` and prints the address to type into the app.
**Ctrl-C** quits and clears the display. To start it on every boot, see
[section 10 of the install guide](basic_installation.md#10-start-automatically-on-boot-optional).

---

## Controls

| Button | Action | Result |
|--------|--------|--------|
| **UP** / **DOWN** | Tap | ±1 minute |
| **UP** / **DOWN** | Hold | Fast scroll — speeds up the longer you hold (±1 → ±5 → ±10) |
| **START** | Tap while idle | Start |
| **START** | Tap while running | Pause |
| **START** | Tap while paused | Resume |
| **START** | Tap when finished | Back to 5:00 |

The time is **locked while running** — pause first to change it. At zero the
clock shows **BITTI** (Turkish for *finished*) and blinks until you reset it.

---

## Control it from your phone

Both devices must be on the same Wi-Fi. The clock serves an HTTP + JSON API on
port **8080**, and there is nothing to configure beyond typing its address.

- **Android app** — grab the APK from
  [Releases](https://github.com/ayladikumen/Exact-Hour/releases), install it, tap
  the connection pill and enter `192.168.x.x:8080`.
- **Any browser** — open `http://<pi-ip>:8080/` for the built-in web remote.

### The API

```
GET  /api/status                     everything below, as JSON
POST /api/toggle                     the START button: start / pause / resume / clear
POST /api/start  /pause  /resume  /reset
POST /api/adjust {"delta": 5}        ± minutes
POST /api/set    {"minutes": 25, "seconds": 0}
POST /api/text   {"text": "MOLA"}    text on the display
```

```json
{ "state": "RUNNING", "minutes": 24, "seconds": 13,
  "remaining_seconds": 1453, "display": "24:13",
  "max_minutes": 270, "name": "Exact Hour",
  "message": null, "automation": null }
```

`adjust` and `set` obey the same "locked while running" rule as the buttons, so
the app and the physical buttons can never disagree.

**One thread owns the hardware.** The timer and the LED matrix are touched only
by the main loop. The HTTP server runs in its own thread and can *only* put a
command on a queue and read a status snapshot — it never calls the timer
directly. Two threads on one SPI bus would corrupt the display, so this rule is
the reason a burst of requests can't garble the clock or skew the countdown.

---

## Automations

An automation is **a sequence of countdowns**. Pomodoro is "25 minutes, then 5,
four times over". That is the entire vocabulary, because it is everything a
countdown clock can actually do.

Five presets ship in [`automations/`](automations/): `timer`, `pomodoro`,
`intervals`, `reminder` and `stretch`.

```
GET  /api/automations                          the menu
POST /api/automations/run    {"template": "pomodoro", "params": {"work": 50}}
POST /api/automations/stop
POST /api/automations/upload {…a preset…}
```

While one runs, `/api/status` reports where it is:

```json
"automation": { "running": true, "name": "Pomodoro", "label": "Work",
                "step": 3, "steps": 8, "error": null }
```

Between steps the clock holds on **BITTI** for two seconds so you actually see
each one land. Pressing **RESET** cancels the automation — pause and resume just
make it wait.

### Presets are data, never code

The plan is for the phone app to hold a small LLM, so you can say *"help me focus
for two hours"* and get a working automation. Small models get things wrong, so
this one is never allowed to write code or invent behaviour. All it may do is:

```
pick a preset id   +   fill in its numbers
```

The clock reads numbers out of a preset it already trusts and **executes nothing
it was sent**. Every request is checked against that preset's own `min`/`max` and
refused with a sentence worth showing the user — or feeding back to the model for
another try. [`automations/README.md`](automations/README.md) has the preset
format and the exact prompt contract.

---

## Text on the display

The clock can show any text, still or scrolling — that is what lets automation
steps announce themselves (Pomodoro says WORK / BREAK, `stretch` names each move).

```
POST /api/text {"text": "MOLA BİTTİ", "mode": "auto", "speed": 14, "hold": 3}
```

`static` sits still · `scroll` slides right-to-left · `auto` picks for you
(still if it fits in 32 px, otherwise scroll). Empty text clears it. Lower case
is upper-cased and Turkish letters fold onto ASCII (`İ`→`I`).

A message sits **on top of** the clock: the countdown keeps running underneath
and the time reappears the moment the text is done. Showing text can never
disturb the timing — the worst it can do is hide the digits for a second or two.

---

## What's in the repo

| File | What it does |
|------|--------------|
| `main.py` | The clock — state machine, buttons, display, main loop |
| `text_display.py` | The bitmap font and the scroller |
| `remote_control.py` | The HTTP + JSON API and the command bus |
| `automations.py` | Preset library, validation, and the sequence runner |
| `automations/*.json` | The presets themselves |
| `web_remote.html` | The browser remote served at `/` |
| `android-app/` | The Android app (Kotlin + Jetpack Compose) |
| `dev/` | PC-side demo server and test suites — no hardware needed |
| `basic_installation.md` | The full setup walkthrough |
| `claude.md` | Design notes: why things are built the way they are |
| `beta_v1.ino` | The original Arduino sketch this was ported from |

`text_display.py`, `remote_control.py` and `automations.py` have **zero hardware
dependencies** — standard library only. That is deliberate: it means the
interesting parts run and get tested on any laptop.

---

## Working on it without a Pi

```bash
py dev/demo_server.py            # a real, ticking clock at http://localhost:8731/
py dev/test_text.py              # 34 tests - font and scrolling
py dev/test_automations.py       # 57 tests - presets, validation, the runner
py dev/test_remote_control.py    # 26 tests - the whole API
```

The demo server runs the *real* API against an in-memory timer that counts down
properly, so you can build against it — including the automation endpoints — with
no hardware plugged in.

---

## Status

Working: the clock, the API, automations, text, and the Android remote.
All 117 tests pass on a PC and everything has been verified end to end against
the demo server. **It has not yet been run on real Pi hardware.**

Next: an LLM chat in the app that picks a preset for you, and the enclosure.

The Android app currently does timer control — presets, ± steppers, start/pause,
reset. Automations and text are API-only for now.

---

## License

MIT — see [`LICENSE`](LICENSE).
