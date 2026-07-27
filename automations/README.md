# Automation presets

Every file in this folder is one **preset**: a named sequence of countdowns the
clock knows how to run. They are plain JSON *data* — the clock reads numbers out
of them, it never executes anything.

**Only Claude adds or removes files here.** The phone app (and the small LLM
inside it) may only *pick* a preset and *fill in its numbers*. That is the whole
safety story: a model that hallucinates cannot invent behaviour, only get
rejected with a readable error.

---

## The format

```json
{
  "id": "pomodoro",                     // lower-case a-z 0-9 - _ , also the filename
  "name": "Pomodoro",                   // shown in the app
  "description": "Work, then a short break, repeated.",   // what the LLM matches against
  "params": [                           // the numbers the app may choose
    {"name": "work",   "label": "Work minutes",  "default": 25, "min": 1, "max": 270},
    {"name": "rest",   "label": "Break minutes", "default": 5,  "min": 1, "max": 60},
    {"name": "rounds", "label": "Rounds",        "default": 4,  "min": 1, "max": 12}
  ],
  "repeat": "rounds",                   // a number, or the name of a param
  "steps": [                            // one countdown each, run in order
    {"label": "Work",  "text": "WORK",  "minutes": "work"},
    {"label": "Break", "text": "BREAK", "minutes": "rest"}
  ]
}
```

- `minutes` / `seconds` on a step: a number, or the name of a param. Both
  default to `0`; seconds ≥ 60 roll into minutes (`90` → `1:30`).
- `text` on a step is optional: the clock shows it for ~2 s when the step
  starts, *over* the countdown, which is already running underneath. Six
  characters or fewer stay still; longer text scrolls. A step with no `text`
  clears whatever was up, so every step starts from a known screen.
- A step may not be zero-length, may not exceed `MAX_MINUTES` (270), and a run
  may not expand to more than 200 steps.
- Everything is validated on load *and* on upload — a broken file is skipped and
  reported at boot, it never stops the clock.

To add a preset: drop a `.json` file here, restart the clock (or push it with
`POST /api/automations/upload`).

---

## The API

| Request | Does |
|---|---|
| `GET /api/automations` | `{"templates": [ …every preset… ]}` — the app's whole menu |
| `POST /api/automations/run` `{"template": "pomodoro", "params": {"work": 50}}` | start it; replies with the usual status |
| `POST /api/automations/stop` | cancel and reset the clock |
| `POST /api/automations/upload` `{ …a template… }` | save a preset to the clock; replies `{"ok": true, "id": …}` or `{"ok": false, "error": "…"}` |

Text can also be put on the clock directly, outside any automation:

`POST /api/text {"text": "MOLA BİTTİ", "mode": "auto", "speed": 14, "repeat": 1,
"hold": 3}` — `mode` is `static` (sit still for `hold` seconds), `scroll` (slide
right-to-left `repeat` times at `speed` px/sec), or `auto` (still if it fits,
otherwise scroll). Empty text clears it. Lower case is upper-cased, Turkish
letters fold onto ASCII (`İ`→`I`), and anything the font can't draw becomes a
space. The current message shows up in `GET /api/status` as `"message"`.

While one runs, `GET /api/status` carries an extra field:

```json
"automation": {"running": true, "name": "Pomodoro", "label": "Work",
               "step": 3, "steps": 8, "error": null}
```

It is `null` when nothing is running and nothing went wrong. If a run request is
refused, `automation.error` holds the reason (and a running automation is left
alone). Pressing **RESET** on the clock — or `POST /api/reset` — cancels the
automation; pause/resume just makes it wait.

---

## The LLM contract (app side)

Fetch `GET /api/automations` once, then give the model **only** this and make it
answer with **only** JSON:

```
You control a countdown clock. Choose ONE automation from the list and fill in
its settings. Reply with JSON only, no words around it:

  {"template": "<id from the list>", "params": {"<setting>": <whole number>}}

Rules:
- Use only ids and setting names from the list. Never invent one.
- Every value is a whole number inside the setting's min..max.
- Leave a setting out to use its default.
- If nothing fits, reply {"error": "<short reason>"}.

Automations:
- timer      Timer      One plain countdown.   minutes 0..270 (10), seconds 0..59 (0)
- pomodoro   Pomodoro   Work then a break…     work 1..270 (25), rest 1..60 (5), rounds 1..12 (4)
- …one line per template, built from the catalog…
```

Then `POST` the model's JSON straight to `/api/automations/run`. Do **not**
validate it in the app — the clock already does, precisely, and its error
message is written to be shown to the user or fed back to the model for a second
attempt.
