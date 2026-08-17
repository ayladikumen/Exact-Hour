#!/usr/bin/env python3
# =============================================================================
#  Exact Hour - Automations  (automations.py)
# -----------------------------------------------------------------------------
#  An "automation" is just a SEQUENCE OF COUNTDOWNS. For example:
#       Pomodoro = 25 min, then 5 min, repeated 4 times.
#  That is the entire vocabulary - it is everything a countdown clock can
#  actually do - and keeping it that small is the whole point.
#
#  WHY PRESETS INSTEAD OF UPLOADED CODE:
#    The phone app lets a small LLM turn "help me focus for two hours" into an
#    automation. Small models make mistakes, so they are NEVER allowed to write
#    code or invent behaviour. All they may do is:
#
#         pick a template id   +   fill in its numbers
#
#    Templates are plain JSON data (see automations/README.md), hand-written and
#    reviewed, validated here, and rejected with a readable message if anything
#    is off. The clock never executes anything it was sent - it only ever reads
#    numbers out of a template it already trusts.
#
#  Like remote_control.py this file has ZERO hardware dependencies, so it can be
#  tested on a normal PC - see dev/test_automations.py.
# =============================================================================

import json
import os
import re
import threading
import time

# A template id doubles as its filename, so it is restricted to safe characters.
# This is also what stops an uploaded id like "../../main" escaping the folder.
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

MAX_STEPS  = 200      # expanded steps per run - stops a "repeat: 99999" template
STEP_GAP_S = 2.0      # hold on "BITTI" between steps so each finish is visible
MAX_TEXT   = 120      # characters in a step's announcement (text_display.MAX_CHARS)
TEXT_HOLD_S = 2.0     # how long a step's announcement sits on the display
ERROR_TTL_S = 30.0    # how long a refusal stays in status() before it expires -
                      # long enough for the app to poll and show it, short enough
                      # that it doesn't haunt every later status forever

# Templates live next to this file, in automations/.
DEFAULT_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "automations")


# =============================================================================
#  Small validation helpers
# -----------------------------------------------------------------------------
#  Every ValueError raised here ends up in GET /api/status as
#  automation.error, i.e. it is shown to the user (and can be fed back to the
#  LLM so it can correct itself). So the messages are written to be read.
# =============================================================================
def _as_int(value, what):
    """Accept a whole number written the way any client might send it: 25,
    25.0 or "25". Anything else is an error, including True/False."""
    if isinstance(value, bool):
        raise ValueError("{} must be a whole number, not true/false".format(what))
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            pass
    raise ValueError("{} must be a whole number (got {!r})".format(what, value))


def _check_value(value, params, tpl_id):
    """A step's minutes/seconds (and `repeat`) is either a plain number, or the
    name of one of the template's own params."""
    if isinstance(value, str):
        if value not in params:
            raise ValueError("[{}] step uses unknown setting {!r}".format(tpl_id, value))
        return value
    return _as_int(value, "[{}] step value".format(tpl_id))


def _value_of(value, values):
    """Resolve a checked value against the numbers chosen for this run."""
    return values[value] if isinstance(value, str) else value


def _normalise(minutes, seconds):
    """Carry seconds >= 60 into minutes, so a step written as 90 seconds becomes
    1:30 (the display only ever shows 0-59 seconds)."""
    if minutes < 0 or seconds < 0:
        raise ValueError("a step cannot be negative")
    return minutes + seconds // 60, seconds % 60


def check_template(data):
    """Validate one template and return a clean, normalised copy.
    Raises ValueError describing the first problem found."""
    if not isinstance(data, dict):
        raise ValueError("a template must be a JSON object")

    tpl_id = data.get("id")
    if not isinstance(tpl_id, str) or not ID_RE.match(tpl_id):
        raise ValueError("id must be lower-case letters, digits, - or _ "
                         "(got {!r})".format(tpl_id))

    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("[{}] needs a non-empty name".format(tpl_id))
    name = name.strip()

    # --- params: the numbers the app (or its LLM) is allowed to choose --------
    params, order = {}, []
    raw_params = data.get("params") or []
    if not isinstance(raw_params, list):
        raise ValueError("[{}] params must be a list".format(tpl_id))
    for raw in raw_params:
        if not isinstance(raw, dict):
            raise ValueError("[{}] each param must be an object".format(tpl_id))
        p_name = raw.get("name")
        if not isinstance(p_name, str) or not ID_RE.match(p_name):
            raise ValueError("[{}] bad param name {!r}".format(tpl_id, p_name))
        if p_name in params:
            raise ValueError("[{}] duplicate param {!r}".format(tpl_id, p_name))
        low   = _as_int(raw.get("min", 0), "[{}] {}.min".format(tpl_id, p_name))
        high  = _as_int(raw.get("max", 0), "[{}] {}.max".format(tpl_id, p_name))
        dflt  = _as_int(raw.get("default", low), "[{}] {}.default".format(tpl_id, p_name))
        if not low <= dflt <= high:
            raise ValueError("[{}] {} needs min <= default <= max".format(tpl_id, p_name))
        params[p_name] = {"name": p_name, "label": str(raw.get("label") or p_name),
                          "default": dflt, "min": low, "max": high}
        order.append(p_name)

    # --- steps: the countdowns, in order -------------------------------------
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ValueError("[{}] needs at least one step".format(tpl_id))
    steps = []
    for raw in raw_steps:
        if not isinstance(raw, dict):
            raise ValueError("[{}] each step must be an object".format(tpl_id))
        steps.append({"label":   str(raw.get("label") or name),
                      # optional: shown on the clock when the step starts
                      "text":    str(raw.get("text") or "")[:MAX_TEXT],
                      "minutes": _check_value(raw.get("minutes", 0), params, tpl_id),
                      "seconds": _check_value(raw.get("seconds", 0), params, tpl_id)})

    return {"id": tpl_id,
            "name": name,
            "description": str(data.get("description") or ""),
            "params": [params[n] for n in order],
            "repeat": _check_value(data.get("repeat", 1), params, tpl_id),
            "steps": steps}


# =============================================================================
#  Automations - the preset library + the runner
# -----------------------------------------------------------------------------
#  Threading, same rule as everywhere else in this project: everything except
#  catalog() runs on the MAIN loop thread (run/stop/save arrive through the
#  remote_control command bus). catalog() is the one method the HTTP thread
#  calls, and it only reads a dict that is replaced - never mutated - on reload.
# =============================================================================
class Automations:
    def __init__(self, folder=None, max_minutes=270):
        self.folder      = folder or DEFAULT_FOLDER
        self.max_minutes = max_minutes
        self._lock       = threading.Lock()
        self._templates  = {}

        # --- the automation currently on the clock ---
        self._steps       = []      # flat [{label, minutes, seconds}, ...]
        self._index       = 0
        self._name        = None
        self._error       = None
        self._error_at    = None    # when that error was recorded (see ERROR_TTL_S)
        self._finished_at = None    # when the current step hit BITTI

        self.problems = self.reload()

    # ----- the preset library -------------------------------------------------

    def reload(self):
        """Read every *.json in the templates folder. A broken file is skipped
        and reported rather than taking the clock down with it."""
        found, problems = {}, []
        try:
            filenames = sorted(os.listdir(self.folder))
        except OSError:
            filenames = []
        for filename in filenames:
            if not filename.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.folder, filename), "r", encoding="utf-8") as fh:
                    tpl = check_template(json.load(fh))
            except (OSError, ValueError) as exc:
                problems.append("{}: {}".format(filename, exc))
                continue
            found[tpl["id"]] = tpl
        with self._lock:
            self._templates = found
        self.problems = problems
        return problems

    def catalog(self):
        """Every preset the app may choose from - this is what GET
        /api/automations returns and what the app builds its LLM prompt from.
        Safe to call from the HTTP thread (read-only, see the note above)."""
        with self._lock:
            templates = self._templates
        return [templates[key] for key in sorted(templates)]

    def save(self, data):
        """Store a template pushed from the app (POST /api/automations/upload).
        The body is DATA, never code: it is validated, proven to expand with its
        own defaults, and only then written as <id>.json."""
        try:
            tpl = check_template(data)
            self._expand(tpl, {})            # prove the defaults produce a real run
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        try:
            os.makedirs(self.folder, exist_ok=True)
            with open(os.path.join(self.folder, tpl["id"] + ".json"), "w",
                      encoding="utf-8") as fh:
                json.dump(tpl, fh, indent=2)
        except OSError as exc:
            return {"ok": False, "error": "could not save: {}".format(exc)}
        self.reload()
        return {"ok": True, "id": tpl["id"]}

    # ----- running one -------------------------------------------------------

    def run(self, timer, template_id, params=None):
        """Start an automation on the clock. Returns True, or False with the
        reason left in status()["error"] - this is where a small LLM's mistakes
        are caught and turned into something the user can read."""
        self._error    = None        # every attempt starts from a clean slate, so
        self._error_at = None        # a retry never shows the PREVIOUS refusal
        with self._lock:
            tpl = self._templates.get(template_id)
        if tpl is None:
            return self._fail("no automation called {!r}".format(template_id))
        try:
            steps = self._expand(tpl, params)
        except ValueError as exc:
            return self._fail(str(exc))

        self._name        = tpl["name"]
        self._steps       = steps
        self._index       = 0
        self._finished_at = None
        self._start_step(timer)
        return True

    def stop(self, timer):
        """Cancel the automation and put the clock back to idle."""
        self._steps       = []
        self._index       = 0
        self._name        = None
        self._error       = None
        self._error_at    = None
        self._finished_at = None
        timer.cmd_reset()

    def tick(self, timer, now=None):
        """Called once per main-loop iteration. Moves on to the next countdown
        when the current one finishes, and gives up if the user resets the
        clock by hand (that is the manual escape hatch)."""
        now = time.monotonic() if now is None else now

        # Let an old refusal go. A rejected run leaves no steps, so this has to
        # happen BEFORE the early return below - otherwise the message would sit
        # in every /api/status reply for the rest of the day.
        if self._error_at is not None and now - self._error_at >= ERROR_TTL_S:
            self._error    = None
            self._error_at = None

        if not self._steps:
            return

        if timer.state == "FINISHED":
            if self._finished_at is None:
                self._finished_at = now          # let "BITTI" be seen for a moment
            elif now - self._finished_at >= STEP_GAP_S:
                self._finished_at = None
                self._index += 1
                if self._index >= len(self._steps):
                    self._steps = []             # all done - leave BITTI showing
                    self._index = 0
                    self._name  = None
                else:
                    self._start_step(timer)
        elif timer.state == "IDLE":
            self._steps = []                     # someone pressed RESET - stop
            self._index = 0
            self._name  = None
        else:
            self._finished_at = None             # RUNNING / PAUSED - keep waiting

    def status(self):
        """Goes into GET /api/status as "automation" (None when there is
        nothing to report)."""
        if not self._steps and self._error is None:
            return None
        step = self._steps[self._index] if self._steps else None
        return {"running": bool(self._steps),
                "name":    self._name,
                "label":   step["label"] if step else None,
                "step":    self._index + 1 if step else 0,
                "steps":   len(self._steps),
                "error":   self._error}

    # ----- internals ----------------------------------------------------------

    def _fail(self, message):
        """Record why a request was refused. A bad request never disturbs an
        automation that is already running."""
        self._error    = message
        self._error_at = time.monotonic()
        return False

    def _start_step(self, timer):
        """Put the current step on the clock and start it. cmd_reset() first
        because cmd_set/cmd_start are deliberately ignored unless the timer is
        IDLE - resetting guarantees they land whatever state we came from."""
        step = self._steps[self._index]
        timer.cmd_reset()
        timer.cmd_set(step["minutes"], step["seconds"])
        timer.cmd_start()
        # The announcement sits OVER the countdown, which is already running
        # underneath - the time reappears when the text is done. Sent even when
        # the step has no text, because empty text clears the display: every
        # step should start from a known screen, not the last one's leftovers.
        timer.cmd_text(step["text"], hold=TEXT_HOLD_S)

    def _expand(self, tpl, params):
        """Turn a template + the app's chosen numbers into the flat list of
        countdowns to run."""
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise ValueError('params must be an object, like {"work": 25}')

        known = {p["name"]: p for p in tpl["params"]}
        for name in params:
            if name not in known:
                raise ValueError("{} has no setting called {!r} (it has: {})".format(
                    tpl["id"], name, ", ".join(sorted(known)) or "none"))

        values = {}
        for name, spec in known.items():
            value = _as_int(params[name], name) if name in params else spec["default"]
            if not spec["min"] <= value <= spec["max"]:
                raise ValueError("{} must be between {} and {} (got {})".format(
                    name, spec["min"], spec["max"], value))
            values[name] = value

        repeat = _value_of(tpl["repeat"], values)
        if repeat < 1:
            raise ValueError("repeat must be at least 1 (got {})".format(repeat))

        steps = []
        for _ in range(repeat):
            for raw in tpl["steps"]:
                minutes, seconds = _normalise(_value_of(raw["minutes"], values),
                                              _value_of(raw["seconds"], values))
                if minutes > self.max_minutes:
                    raise ValueError("a step of {} min is over the {} min limit".format(
                        minutes, self.max_minutes))
                if minutes == 0 and seconds == 0:
                    raise ValueError("a step cannot be 0 long")
                steps.append({"label": raw["label"], "text": raw["text"],
                              "minutes": minutes, "seconds": seconds})
                if len(steps) > MAX_STEPS:
                    raise ValueError("that is more than {} steps - too long".format(MAX_STEPS))
        return steps
