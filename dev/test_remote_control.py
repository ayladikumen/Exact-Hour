#!/usr/bin/env python3
# =============================================================================
#  Self-test for remote_control.py  (runs on a normal PC - no hardware needed)
# -----------------------------------------------------------------------------
#  It spins up the REAL HTTP server from remote_control.py, but points it at a
#  FakeTimer that mimics the ExactHour state machine in memory (no LED, no SPI,
#  no GPIO). A tiny background thread plays the role of main.py's loop (it pumps
#  the command bus). Then we hit every endpoint with urllib and assert the JSON
#  contract the Android app relies on.
#
#  Run:  py dev/test_remote_control.py   (from the repo root)
# =============================================================================

import http.client
import io
import json
import threading
import time
import urllib.request
import urllib.error

# This script lives in dev/; add the repo root (its parent dir) to the import
# path so `import remote_control` resolves no matter where it's run from.
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import remote_control as rc
from text_display import Message


# ----- defaults mirrored from main.py ----------------------------------------
START_MINUTES = 5
MAX_MINUTES   = 270


# =============================================================================
#  FakeTimer - the same command surface as ExactHour, pure in-memory.
#  Transitions match main.py: IDLE -> RUNNING -> PAUSED -> FINISHED.
# =============================================================================
class FakeTimer:
    def __init__(self):
        self.state   = "IDLE"
        self.minutes = START_MINUTES
        self.seconds = 0
        self.message = None          # text overlay, mirrors ExactHour

    # --- the command surface remote_control.apply_command() calls ---
    def cmd_toggle(self):
        if self.state == "IDLE":
            self.state = "RUNNING"
        elif self.state == "RUNNING":
            self.state = "PAUSED"
        elif self.state == "PAUSED":
            self.state = "RUNNING"
        elif self.state == "FINISHED":
            self._reset()

    def cmd_start(self):
        if self.state == "IDLE":
            self.state = "RUNNING"

    def cmd_pause(self):
        if self.state == "RUNNING":
            self.state = "PAUSED"

    def cmd_resume(self):
        if self.state == "PAUSED":
            self.state = "RUNNING"

    def cmd_reset(self):
        self._reset()

    def cmd_adjust(self, delta):
        if self.state == "FINISHED":      # any adjust clears the finished screen (mirrors main.py)
            self._reset()
            return
        if self.state == "RUNNING":
            return                        # locked while running - pause first
        self.minutes = max(0, min(MAX_MINUTES, self.minutes + delta))
        self.seconds = 0

    def cmd_set(self, minutes, seconds=0):
        if self.state == "FINISHED":      # clear the finished screen first, then apply (mirrors main.py)
            self._reset()
        if self.state == "RUNNING":
            return                        # locked while running - pause first
        self.minutes = max(0, min(MAX_MINUTES, minutes))
        self.seconds = max(0, min(59, seconds))

    def cmd_text(self, text, mode="auto", speed=None, repeat=None, hold=None):
        msg = Message(text, 32, mode, speed, repeat, hold)
        self.message = None if msg.blank() else msg

    def _reset(self):
        self.state   = "IDLE"
        self.minutes = START_MINUTES
        self.seconds = 0

    def _time_text(self):
        if self.minutes >= 60:
            return "{}:{:02d}:{:02d}".format(self.minutes // 60, self.minutes % 60, self.seconds)
        return "{:02d}:{:02d}".format(self.minutes, self.seconds)

    def status_dict(self):
        return {
            "state": self.state,
            "minutes": self.minutes,
            "seconds": self.seconds,
            "remaining_seconds": self.minutes * 60 + self.seconds,
            "display": "BITTI" if self.state == "FINISHED" else self._time_text(),
            "max_minutes": MAX_MINUTES,
            "name": "Exact Hour",
            "message": self.message.text if self.message is not None else None,
        }


# =============================================================================
#  Tiny test helpers
# =============================================================================
PORT = 8137
BASE = f"http://127.0.0.1:{PORT}"

_passed = 0
_failed = 0


def check(label, condition, detail=""):
    global _passed, _failed
    if condition:
        _passed += 1
        print(f"  PASS  {label}")
    else:
        _failed += 1
        print(f"  FAIL  {label}   {detail}")


def get(path):
    try:
        with urllib.request.urlopen(BASE + path, timeout=3) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def post(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method="POST")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


# =============================================================================
#  Run the suite
# =============================================================================
def main():
    timer   = FakeTimer()
    control = rc.RemoteControl()
    control.publish(timer.status_dict())     # seed the snapshot before serving

    # Background "main loop": pump the bus ~200x/sec, like main.py does.
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            rc.pump(timer, control)
            time.sleep(0.005)

    threading.Thread(target=loop, daemon=True).start()
    control.start_server(host="127.0.0.1", port=PORT)
    time.sleep(0.2)                          # let the server bind

    print("=== remote_control.py self-test ===\n")

    # 1) initial status
    code, s = get("/api/status")
    check("GET /api/status -> 200", code == 200, f"got {code}")
    check("initial state IDLE", s.get("state") == "IDLE", s)
    check("initial display 05:00", s.get("display") == "05:00", s)
    check("status has all keys",
          all(k in s for k in ("state", "minutes", "seconds", "remaining_seconds",
                               "display", "max_minutes", "name")), s)

    # 2) set an absolute time while idle
    code, s = post("/api/set", {"minutes": 25, "seconds": 0})
    check("POST /api/set 25 -> running display 25:00",
          s.get("display") == "25:00" and s.get("minutes") == 25, s)

    # 3) adjust up/down while idle
    _, s = post("/api/adjust", {"delta": 5})
    check("adjust +5 -> 30:00", s.get("display") == "30:00", s)
    _, s = post("/api/adjust", {"delta": -10})
    check("adjust -10 -> 20:00", s.get("display") == "20:00", s)

    # 4) adjust clamps at the ceiling
    _, s = post("/api/set", {"minutes": 65})
    check("set 65 -> H:MM:SS format 1:05:00", s.get("display") == "1:05:00", s)
    _, s = post("/api/adjust", {"delta": 1000})
    check("adjust beyond max clamps to 270", s.get("minutes") == MAX_MINUTES, s)

    # 5) start (toggle) -> RUNNING, and adjust is now locked
    post("/api/set", {"minutes": 10})
    _, s = post("/api/toggle")
    check("toggle from idle -> RUNNING", s.get("state") == "RUNNING", s)
    _, s = post("/api/adjust", {"delta": 5})
    check("adjust ignored while RUNNING", s.get("minutes") == 10, s)

    # 6) pause / resume
    _, s = post("/api/toggle")
    check("toggle while RUNNING -> PAUSED", s.get("state") == "PAUSED", s)
    _, s = post("/api/adjust", {"delta": 5})
    check("adjust allowed while PAUSED -> 15", s.get("minutes") == 15, s)
    _, s = post("/api/resume")
    check("resume -> RUNNING", s.get("state") == "RUNNING", s)

    # 7) explicit pause/start endpoints
    _, s = post("/api/pause")
    check("pause endpoint -> PAUSED", s.get("state") == "PAUSED", s)
    _, s = post("/api/reset")
    check("reset -> IDLE 05:00", s.get("state") == "IDLE" and s.get("display") == "05:00", s)
    _, s = post("/api/start")
    check("start endpoint from idle -> RUNNING", s.get("state") == "RUNNING", s)

    # 7c) text on the display
    _, s = post("/api/text", {"text": "Merhaba dünya!", "mode": "scroll", "speed": 20})
    check("POST /api/text shows text (folded to the font)",
          s.get("message") == "MERHABA DUNYA!", s)
    _, s = post("/api/text", {"text": ""})
    check("empty text clears the message", s.get("message") is None, s)
    _, s = post("/api/text", {"text": "OK", "speed": "fast", "hold": None})
    check("nonsense options fall back to defaults", s.get("message") == "OK", s)
    post("/api/text", {"text": ""})

    # 7b) the built-in web remote is served at GET /
    req = urllib.request.Request(BASE + "/")
    with urllib.request.urlopen(req, timeout=3) as r:
        web_code = r.status
        web_ctype = r.headers.get("Content-Type", "")
        web_body = r.read().decode("utf-8", "replace")
    check("GET / serves the web remote HTML",
          web_code == 200 and "text/html" in web_ctype and "EXACT HOUR" in web_body,
          f"{web_code} {web_ctype}")

    # 8) unknown routes
    code, _ = get("/api/nope")
    check("unknown GET -> 404", code == 404, f"got {code}")
    code, _ = post("/api/nope")
    check("unknown POST -> 404", code == 404, f"got {code}")

    # 8b) this server was started without an automations library, so those
    #     routes must not exist (see dev/test_automations.py for the real ones)
    code, _ = get("/api/automations")
    check("automations GET -> 404 when disabled", code == 404, f"got {code}")
    code, _ = post("/api/automations/run", {"template": "pomodoro"})
    check("automations POST -> 404 when disabled", code == 404, f"got {code}")

    # 9) malformed body doesn't crash, just no-ops the value
    post("/api/reset")
    req = urllib.request.Request(BASE + "/api/adjust", data=b"{not json}", method="POST")
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=3) as r:
        s = json.loads(r.read())
    check("malformed JSON body handled (no change)", s.get("minutes") == START_MINUTES, s)

    # 10) a body we refuse to read must not poison a keep-alive connection.
    #     We speak HTTP/1.1, so an unread body would be parsed as the NEXT
    #     request on that socket and every later request on it would be garbage.
    #     http.client keeps the connection alive, so this is a real regression test.
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=3)
    oversized = json.dumps({"text": "x" * (rc.MAX_BODY_SIZE + 2000)})
    conn.request("POST", "/api/text", body=oversized,
                 headers={"Content-Type": "application/json"})
    r = conn.getresponse()
    r.read()
    check("oversized body still answered", r.status == 200, f"got {r.status}")
    check("oversized body closes the connection instead of desyncing it",
          r.will_close, dict(r.getheaders()))
    conn.close()
    code, s = get("/api/status")           # the server itself is unharmed
    check("server healthy after an oversized body", code == 200 and "state" in s, s)

    # 11) an unexpected crash inside a handler must answer 500, not hang the
    #     client on a connection that never receives anything.
    original_snapshot = rc.RemoteControl.snapshot
    original_stderr = sys.stderr
    rc.RemoteControl.snapshot = lambda self: 1 / 0
    sys.stderr = io.StringIO()          # the handler prints the traceback on
    try:                                # purpose; keep it out of the suite output
        code, _ = get("/api/status")
        ok = code == 500
    except Exception as exc:
        code, ok = repr(exc), False
    finally:
        rc.RemoteControl.snapshot = original_snapshot
        sys.stderr = original_stderr
    check("a crashing handler replies 500 (never a silent hang)", ok, f"got {code}")
    code, s = get("/api/status")
    check("server healthy after a handler crash", code == 200 and "state" in s, s)

    stop.set()
    control.stop_server()

    print(f"\n=== {_passed} passed, {_failed} failed ===")
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
