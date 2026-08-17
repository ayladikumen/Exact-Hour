#!/usr/bin/env python3
# =============================================================================
#  Self-test for automations.py  (runs on a normal PC - no hardware needed)
# -----------------------------------------------------------------------------
#  Two halves:
#    1) the runner driven directly against the FakeTimer from
#       test_remote_control.py, with time injected so the step gap is instant;
#    2) the real HTTP server, to prove the four /api/automations routes.
#
#  Uploads are written to a temporary folder, so the shipped presets in
#  automations/ are never touched.
#
#  Run:  py dev/test_automations.py   (from the repo root)
# =============================================================================

import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

DEV_DIR  = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = os.path.dirname(DEV_DIR)
sys.path.insert(0, REPO_DIR)      # so `import automations` / `remote_control` work
sys.path.insert(0, DEV_DIR)       # so we can reuse the FakeTimer

import automations as autom
import remote_control as rc
from test_remote_control import FakeTimer


# =============================================================================
#  Tiny test helpers (same style as test_remote_control.py)
# =============================================================================
PORT = 8139
BASE = "http://127.0.0.1:{}".format(PORT)

_passed = 0
_failed = 0


def check(label, condition, detail=""):
    global _passed, _failed
    if condition:
        _passed += 1
        print("  PASS  {}".format(label))
    else:
        _failed += 1
        print("  FAIL  {}   {}".format(label, detail))


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=3) as r:
        return r.status, json.loads(r.read())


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


def finish_step(runner, timer, at):
    """Pretend the current countdown hit zero, then let the step gap elapse."""
    timer.state = "FINISHED"
    runner.tick(timer, now=at)                        # notice the finish
    runner.tick(timer, now=at + autom.STEP_GAP_S)     # gap over -> move on


# =============================================================================
def test_presets():
    print("\n[presets]")
    runner = autom.Automations(max_minutes=270)
    check("shipped presets all load", runner.problems == [], runner.problems)

    ids = [t["id"] for t in runner.catalog()]
    check("catalog holds the shipped presets",
          ids == ["intervals", "pomodoro", "reminder", "stretch", "timer"], ids)

    ok = True
    for tpl in runner.catalog():
        try:
            runner._expand(tpl, {})       # every preset must work on its defaults
        except ValueError as exc:
            ok = False
            print("        {} -> {}".format(tpl["id"], exc))
    check("every preset expands with its defaults", ok)


def test_running():
    print("\n[running]")
    runner = autom.Automations(max_minutes=270)
    timer  = FakeTimer()

    started = runner.run(timer, "pomodoro", {"work": 50, "rest": 10, "rounds": 2})
    s = runner.status()
    check("run pomodoro -> True", started is True)
    check("2 rounds -> 4 steps", s["steps"] == 4, s)
    check("clock is counting the first work block",
          timer.state == "RUNNING" and timer.minutes == 50, timer.status_dict())
    check("status names the step",
          s["running"] and s["name"] == "Pomodoro" and s["label"] == "Work"
          and s["step"] == 1 and s["error"] is None, s)

    # The gap: "BITTI" has to stay up for a moment before the next step.
    timer.state = "FINISHED"
    runner.tick(timer, now=100.0)
    check("holds on BITTI when a step finishes",
          timer.state == "FINISHED" and runner.status()["step"] == 1, runner.status())
    runner.tick(timer, now=100.0 + autom.STEP_GAP_S - 0.1)
    check("still holding just before the gap is up", runner.status()["step"] == 1)
    runner.tick(timer, now=100.0 + autom.STEP_GAP_S)
    s = runner.status()
    check("gap over -> step 2 starts the break",
          s["step"] == 2 and s["label"] == "Break"
          and timer.state == "RUNNING" and timer.minutes == 10, (s, timer.minutes))

    finish_step(runner, timer, 200.0)                 # -> work 2
    check("step 3 is the second work block",
          runner.status()["step"] == 3 and timer.minutes == 50, runner.status())
    finish_step(runner, timer, 300.0)                 # -> break 2
    finish_step(runner, timer, 400.0)                 # -> done
    check("last step ends the automation", runner.status() is None, runner.status())
    check("the clock is left showing BITTI", timer.state == "FINISHED", timer.state)

    # A manual RESET is the escape hatch.
    runner.run(timer, "pomodoro", {})
    timer.cmd_reset()                                 # user pressed RESET
    runner.tick(timer, now=500.0)
    check("resetting the clock cancels the automation", runner.status() is None)

    # A refusal is worth showing the user, but it must not haunt every later
    # status forever - a rejected run leaves no steps, so nothing else would
    # ever clear it.
    runner.run(timer, "no-such-thing")
    check("a refusal is reported",
          "no automation called" in (runner.status() or {}).get("error", ""),
          runner.status())
    runner.tick(timer, now=runner._error_at + 5)
    check("the refusal survives long enough for the app to poll it",
          runner.status() is not None, runner.status())
    runner.tick(timer, now=runner._error_at + autom.ERROR_TTL_S + 1)
    check("a stale refusal expires instead of sticking forever",
          runner.status() is None, runner.status())
    runner.run(timer, "no-such-thing")                # refuse again...
    runner.run(timer, "pomodoro", {})                 # ...then a good run
    check("a successful run clears the previous refusal",
          runner.status()["error"] is None, runner.status())
    runner.stop(timer)

    # ...and so does the stop endpoint.
    runner.run(timer, "reminder", {"every": 3, "times": 2})
    runner.stop(timer)
    check("stop() cancels and resets the clock",
          runner.status() is None and timer.state == "IDLE" and timer.minutes == 5,
          timer.status_dict())


def test_step_text():
    print("\n[step text]")
    runner = autom.Automations(max_minutes=270)
    timer  = FakeTimer()

    runner.run(timer, "stretch", {"hold": 30, "rounds": 1})
    check("the stretch preset announces its first move",
          timer.message is not None and timer.message.text == "NECK",
          timer.message and timer.message.text)
    check("...over a countdown that is already running",
          timer.state == "RUNNING" and timer.seconds == 30, timer.status_dict())

    finish_step(runner, timer, 100.0)
    check("the next step announces itself too", timer.message.text == "ARMS",
          timer.message.text)

    # Pomodoro says WORK / BREAK; reminder says nothing at all.
    runner.run(timer, "pomodoro", {"rounds": 1})
    check("pomodoro announces WORK", timer.message.text == "WORK", timer.message.text)
    finish_step(runner, timer, 200.0)
    check("...then BREAK", timer.message.text == "BREAK", timer.message.text)

    # Reminder has no step text, so starting it must clear the old BREAK -
    # every step begins from a known screen, not the last one's leftovers.
    runner.run(timer, "reminder", {"every": 5, "times": 1})
    check("a preset with no text clears the previous announcement",
          timer.message is None, timer.message and timer.message.text)


def test_rejections():
    print("\n[rejections]")
    runner = autom.Automations(max_minutes=270)
    timer  = FakeTimer()

    def refused(label, template, params, expect):
        ok = runner.run(timer, template, params) is False
        err = (runner.status() or {}).get("error") or ""
        check(label, ok and expect in err, err or "no error recorded")

    refused("unknown template", "pomodoroo", {}, "no automation called")
    refused("unknown setting", "pomodoro", {"workk": 5}, "has no setting called")
    refused("value over max", "pomodoro", {"rounds": 99}, "must be between 1 and 12")
    refused("value under min", "intervals", {"work": 0}, "must be between 5 and 600")
    refused("not a number", "pomodoro", {"work": "soon"}, "must be a whole number")
    refused("true/false is not a number", "pomodoro", {"work": True}, "not true/false")
    refused("params must be an object", "pomodoro", ["work", 25], "must be an object")

    # A refused request must never disturb an automation that is already running.
    runner.run(timer, "reminder", {"every": 7, "times": 3})
    runner.run(timer, "nope", {})
    s = runner.status()
    check("a refused request leaves the running one alone",
          s["running"] and s["steps"] == 3 and timer.minutes == 7
          and "no automation called" in s["error"], s)


def test_values():
    print("\n[values]")
    runner = autom.Automations(max_minutes=270)
    timer  = FakeTimer()

    runner.run(timer, "intervals", {"work": 90, "rest": 30, "rounds": 1})
    check("90 seconds becomes 1:30",
          timer.minutes == 1 and timer.seconds == 30, timer.status_dict())

    runner.run(timer, "pomodoro", {"work": "45", "rounds": 1.0})
    check('"45" and 1.0 are accepted as whole numbers',
          timer.minutes == 45 and runner.status()["steps"] == 2, runner.status())

    # A step longer than the clock can show is caught, not clamped.
    small = autom.Automations(max_minutes=30)
    check("a step over max_minutes is refused",
          small.run(timer, "pomodoro", {"work": 60}) is False
          and "over the 30 min limit" in small.status()["error"], small.status())


def test_upload(folder):
    print("\n[upload]")
    runner = autom.Automations(folder=folder, max_minutes=270)
    check("a fresh folder starts empty", runner.catalog() == [])

    good = {"id": "tea", "name": "Tea", "description": "Steep, then rest.",
            "params": [{"name": "steep", "label": "Steep minutes",
                        "default": 3, "min": 1, "max": 10}],
            "steps": [{"label": "Steep", "minutes": "steep"}]}
    check("a valid preset is saved", runner.save(good) == {"ok": True, "id": "tea"})
    check("and shows up in the catalog", [t["id"] for t in runner.catalog()] == ["tea"])
    check("and it is on disk", os.path.exists(os.path.join(folder, "tea.json")))

    timer = FakeTimer()
    runner.run(timer, "tea", {"steep": 4})
    check("the uploaded preset runs", timer.state == "RUNNING" and timer.minutes == 4)

    # Step text is optional and free-form in an uploaded preset too.
    shout = dict(good, id="shout", name="Shout",
                 steps=[{"text": "LET'S GO!", "minutes": "steep"}])
    check("a preset can be uploaded with step text", runner.save(shout)["ok"] is True)
    runner.run(timer, "shout", {})
    check("and its text reaches the display",
          timer.message is not None and timer.message.text == "LET'S GO!",
          timer.message and timer.message.text)

    def rejected(label, body, expect):
        reply = runner.save(body)
        check(label, reply["ok"] is False and expect in reply["error"], reply)

    rejected("an id that escapes the folder",
             dict(good, id="../../main"), "id must be lower-case")
    rejected("a preset with no steps", dict(good, steps=[]), "at least one step")
    rejected("a step using an unknown setting",
             dict(good, steps=[{"minutes": "nope"}]), "unknown setting")
    rejected("min > default", dict(good, params=[{"name": "steep", "default": 0,
                                                  "min": 1, "max": 10}]),
             "min <= default <= max")
    rejected("a preset that would run forever",
             dict(good, repeat=9999), "more than 200 steps")
    rejected("a zero-length step", dict(good, steps=[{"label": "x"}]), "cannot be 0 long")
    rejected("not an object", "pomodoro", "must be a JSON object")

    check("nothing broken got saved",
          [t["id"] for t in runner.catalog()] == ["shout", "tea"])

    # A junk file in the folder is reported, not fatal.
    with open(os.path.join(folder, "broken.json"), "w", encoding="utf-8") as fh:
        fh.write("{ not json")
    problems = runner.reload()
    check("a broken file is skipped and reported",
          len(problems) == 1 and problems[0].startswith("broken.json")
          and [t["id"] for t in runner.catalog()] == ["shout", "tea"], problems)


def test_http(folder):
    print("\n[http]")
    runner  = autom.Automations(folder=folder, max_minutes=270)
    timer   = FakeTimer()
    control = rc.RemoteControl()
    control.publish(timer.status_dict())

    stop = threading.Event()

    def loop():
        while not stop.is_set():
            rc.pump(timer, control, runner)
            time.sleep(0.005)

    threading.Thread(target=loop, daemon=True).start()
    control.start_server(host="127.0.0.1", port=PORT, automations=runner)
    time.sleep(0.2)

    try:
        code, body = get("/api/automations")
        ids = [t["id"] for t in body.get("templates", [])]
        check("GET /api/automations lists the presets",
              code == 200 and ids == ["shout", "tea"], (code, ids))

        _, body = post("/api/automations/run", {"template": "tea", "params": {"steep": 6}})
        check("POST run starts the clock",
              timer.state == "RUNNING" and timer.minutes == 6, body)
        check("the reply is the usual status", body.get("state") == "RUNNING", body)

        post("/api/automations/stop")
        check("POST stop resets the clock",
              timer.state == "IDLE" and runner.status() is None, timer.status_dict())

        _, body = post("/api/automations/run", {"template": "ghost"})
        check("a bad run is refused, not crashed",
              "no automation called" in (runner.status() or {}).get("error", ""),
              runner.status())

        _, body = post("/api/automations/upload",
                       {"id": "walk", "name": "Walk",
                        "steps": [{"label": "Walk", "minutes": 15}]})
        check("POST upload saves", body == {"ok": True, "id": "walk"}, body)
        _, body = get("/api/automations")
        check("the uploaded preset is served",
              [t["id"] for t in body["templates"]] == ["shout", "tea", "walk"], body)

        _, body = post("/api/automations/upload", {"id": "BAD ID", "name": "x"})
        check("POST upload reports why it refused",
              body.get("ok") is False and "id must be" in body.get("error", ""), body)

        _, body = post("/api/automations/upload")     # no body at all
        check("an empty upload is refused cleanly", body.get("ok") is False, body)
    finally:
        stop.set()
        control.stop_server()


# =============================================================================
def main():
    print("=== automations.py self-test ===")
    folder = tempfile.mkdtemp(prefix="exact-hour-automations-")
    try:
        test_presets()
        test_running()
        test_step_text()
        test_rejections()
        test_values()
        test_upload(folder)
        test_http(folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)

    print("\n=== {} passed, {} failed ===".format(_passed, _failed))
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
