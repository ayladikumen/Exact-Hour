#!/usr/bin/env python3
# =============================================================================
#  Exact Hour - Browser DEMO server  (no Raspberry Pi, no LED, no GPIO)
# -----------------------------------------------------------------------------
#  Runs the REAL remote_control.py HTTP server against an in-memory timer that
#  actually counts down in real time, and serves the built-in web remote at
#  http://localhost:<port>/ . Open that in a browser to drive a live Exact Hour
#  timer end-to-end - the same API the Android app uses.
#
#  Run:  py dev/demo_server.py        (binds 127.0.0.1:8731; from repo root)
#        py dev/demo_server.py 9000   (custom port)
# =============================================================================

import os
import sys
import time
import threading

# This script lives in dev/; add the repo root (its parent dir) to the import
# path so `import remote_control` resolves no matter where it's run from.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import remote_control as rc
from automations import Automations
from text_display import Message

START_MINUTES = 5
MAX_MINUTES   = 270


class DemoTimer:
    """Same command surface as main.py's ExactHour, but pure in-memory and it
    ticks down on its own so the browser shows a real countdown."""

    def __init__(self, automation=None):
        self.state      = "IDLE"
        self.minutes    = START_MINUTES
        self.seconds    = 0
        self._anchor    = 0.0       # monotonic time the next tick is measured from
        self.automation = automation
        self.message    = None      # text overlay, mirrors ExactHour

    # --- the command surface remote_control.apply_command() calls ---
    def cmd_toggle(self):
        if self.state == "IDLE":
            self._run()
        elif self.state == "RUNNING":
            self.state = "PAUSED"
        elif self.state == "PAUSED":
            self._run()
        elif self.state == "FINISHED":
            self._reset()

    def cmd_start(self):
        if self.state == "IDLE":
            self._run()

    def cmd_pause(self):
        if self.state == "RUNNING":
            self.state = "PAUSED"

    def cmd_resume(self):
        if self.state == "PAUSED":
            self._run()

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
        """Same text overlay as the real clock - the demo just has no LEDs to
        draw it on, so it keeps the Message and lets it expire on schedule."""
        msg = Message(text, 32, mode, speed, repeat, hold)
        self.message = None if msg.blank() else msg

    def _run(self):
        self.state   = "RUNNING"
        self._anchor = time.monotonic()

    def _reset(self):
        self.state   = "IDLE"
        self.minutes = START_MINUTES
        self.seconds = 0

    def tick(self):
        """Drift-free 1-second countdown, mirroring ExactHour.tick()."""
        if self.message is not None and self.message.update(time.monotonic()) is None:
            self.message = None          # the message has had its time
        if self.state != "RUNNING":
            return
        now = time.monotonic()
        if now - self._anchor < 1.0:
            return
        self._anchor += 1.0
        if self.seconds == 0:
            if self.minutes == 0:
                self.state = "FINISHED"
                return
            self.minutes -= 1
            self.seconds  = 59
        else:
            self.seconds -= 1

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
            "name": "Exact Hour (demo)",
            "message": self.message.text if self.message is not None else None,
            "automation": self.automation.status() if self.automation is not None else None,
        }


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8731

    automation = Automations(max_minutes=MAX_MINUTES)
    timer      = DemoTimer(automation)
    control    = rc.RemoteControl()
    control.publish(timer.status_dict())

    stop = threading.Event()

    def loop():
        # Plays the role of main.py's run() loop: tick the clock, advance any
        # running automation, pump commands.
        while not stop.is_set():
            timer.tick()
            automation.tick(timer)
            rc.pump(timer, control, automation)
            time.sleep(0.02)

    threading.Thread(target=loop, daemon=True).start()

    # Bind on all interfaces so phones on the same Wi-Fi can reach it via the
    # machine's LAN IP (Windows may show a firewall prompt the first time).
    lan_ip = rc.local_ip()
    for candidate in (port, port + 1, port + 2):
        try:
            control.start_server(host="0.0.0.0", port=candidate, automations=automation)
            port = candidate
            break
        except OSError:
            continue
    else:
        raise SystemExit("Could not bind a demo port near {}.".format(port))

    print("Exact Hour demo is live -> http://{}:{}/".format(lan_ip, port))
    print("API base for the Android app -> http://{}:{}/api/".format(lan_ip, port))
    print("Open it in a browser; press Ctrl-C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nDemo stopped.")
    finally:
        # Always release the loop thread and the socket, however we exit.
        stop.set()
        control.stop_server()


if __name__ == "__main__":
    main()
