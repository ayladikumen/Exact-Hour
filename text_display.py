#!/usr/bin/env python3
# =============================================================================
#  Exact Hour - Text on the display  (text_display.py)
# -----------------------------------------------------------------------------
#  Two jobs:
#    1) THE FONT. A tiny 7-pixel-tall bitmap font (a "#" is a lit LED, a "." is
#       off). The digits and the colon are exactly the ones the clock has always
#       used, so the time looks unchanged - the letters and punctuation are new,
#       which is what makes arbitrary text possible.
#    2) THE SCROLLER. `Message` works out WHERE the text should sit at a given
#       moment: still in the middle, or sliding right-to-left when it is too
#       wide for the 32-pixel display. It returns a plain x offset and never
#       touches any hardware, so the whole thing is testable on a PC - see
#       dev/test_text.py.
#
#  Nothing here draws anything. main.py takes the pixels + the offset and blits
#  them onto the MAX7219.
# =============================================================================

GLYPH_HEIGHT = 7

# Longest message we will accept, and the limits every option is clamped to.
MAX_CHARS   = 120
SPEED_RANGE = (1.0, 60.0)      # scroll speed, pixels per second
HOLD_RANGE  = (0.5, 600.0)     # how long a still message stays up, seconds
REPEAT_RANGE = (1, 99)         # how many times a scrolling message crosses

DEFAULT_SPEED  = 14.0
DEFAULT_HOLD   = 3.0
DEFAULT_REPEAT = 1

# Most glyphs are 4 columns wide, which keeps the widest time we ever show
# ("H:MM:SS") inside 32 px. A few letters need 5 to stay readable, and I/T/:
# are narrow on purpose.
GLYPHS = {
    " ": ["...",
          "...",
          "...",
          "...",
          "...",
          "...",
          "..."],
    "0": [".##.", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."],
    "1": [".#..", "##..", ".#..", ".#..", ".#..", ".#..", "###."],
    "2": [".##.", "#..#", "...#", "..#.", ".#..", "#...", "####"],
    "3": ["###.", "...#", "...#", ".##.", "...#", "...#", "###."],
    "4": ["#..#", "#..#", "#..#", "####", "...#", "...#", "...#"],
    "5": ["####", "#...", "#...", "###.", "...#", "...#", "###."],
    "6": [".##.", "#...", "#...", "###.", "#..#", "#..#", ".##."],
    "7": ["####", "...#", "..#.", "..#.", ".#..", ".#..", ".#.."],
    "8": [".##.", "#..#", "#..#", ".##.", "#..#", "#..#", ".##."],
    "9": [".##.", "#..#", "#..#", ".###", "...#", "...#", ".##."],
    ":": ["..", "##", "##", "..", "##", "##", ".."],

    "A": [".##.", "#..#", "#..#", "####", "#..#", "#..#", "#..#"],
    "B": ["###.", "#..#", "#..#", "###.", "#..#", "#..#", "###."],
    "C": [".##.", "#..#", "#...", "#...", "#...", "#..#", ".##."],
    "D": ["###.", "#..#", "#..#", "#..#", "#..#", "#..#", "###."],
    "E": ["####", "#...", "#...", "###.", "#...", "#...", "####"],
    "F": ["####", "#...", "#...", "###.", "#...", "#...", "#..."],
    "G": [".##.", "#..#", "#...", "#.##", "#..#", "#..#", ".##."],
    "H": ["#..#", "#..#", "#..#", "####", "#..#", "#..#", "#..#"],
    "I": ["###", ".#.", ".#.", ".#.", ".#.", ".#.", "###"],
    "J": ["..##", "...#", "...#", "...#", "...#", "#..#", ".##."],
    "K": ["#..#", "#.#.", "##..", "##..", "#.#.", "#..#", "#..#"],
    "L": ["#...", "#...", "#...", "#...", "#...", "#...", "####"],
    "M": ["#...#", "##.##", "#.#.#", "#...#", "#...#", "#...#", "#...#"],
    "N": ["#..#", "##.#", "##.#", "#.##", "#.##", "#..#", "#..#"],
    "O": [".##.", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."],
    "P": ["###.", "#..#", "#..#", "###.", "#...", "#...", "#..."],
    "Q": [".##.", "#..#", "#..#", "#..#", "#.#.", ".##.", "...#"],
    "R": ["###.", "#..#", "#..#", "###.", "#.#.", "#..#", "#..#"],
    "S": [".###", "#...", "#...", ".##.", "...#", "...#", "###."],
    "T": ["###", ".#.", ".#.", ".#.", ".#.", ".#.", ".#."],
    "U": ["#..#", "#..#", "#..#", "#..#", "#..#", "#..#", ".##."],
    "V": ["#...#", "#...#", "#...#", "#...#", ".#.#.", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"],
    "X": ["#..#", "#..#", ".##.", ".##.", ".##.", "#..#", "#..#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["####", "...#", "..#.", ".#..", "#...", "#...", "####"],

    ".": ["..", "..", "..", "..", "..", "##", "##"],
    ",": ["..", "..", "..", "..", "##", "##", "#."],
    "!": ["#", "#", "#", "#", "#", ".", "#"],
    "?": [".##.", "#..#", "...#", "..#.", ".#..", "....", ".#.."],
    "-": ["....", "....", "....", "####", "....", "....", "...."],
    "+": ["...", ".#.", ".#.", "###", ".#.", ".#.", "..."],
    "/": ["...#", "...#", "..#.", ".#..", ".#..", "#...", "#..."],
    "'": ["#", "#", ".", ".", ".", ".", "."],
}

# Turkish letters folded onto the nearest ASCII shape, so "MOLA BİTTİ" draws.
_FOLD = {"ç": "c", "Ç": "C", "ğ": "g", "Ğ": "G", "ı": "i", "İ": "I",
         "ö": "o", "Ö": "O", "ş": "s", "Ş": "S", "ü": "u", "Ü": "U"}


# =============================================================================
#  Turning a string into pixels
# =============================================================================
def clean(text):
    """Upper-case the text, fold Turkish letters onto ASCII, and replace
    anything we have no glyph for with a space - so a message always draws."""
    if text is None:
        return ""
    text = "".join(_FOLD.get(ch, ch) for ch in str(text)[:MAX_CHARS]).upper()
    return "".join(ch if ch in GLYPHS else " " for ch in text)


def width(text, gap=1):
    """Pixel width of `text` once drawn, including the gaps between glyphs."""
    if not text:
        return 0
    return sum(len(GLYPHS[ch][0]) for ch in text) + gap * (len(text) - 1)


def pixels(text, gap=1):
    """Every lit pixel of `text` as (x, y), with x = 0 at its left edge.
    The caller slides the whole set left or right by adding an offset."""
    lit, x = [], 0
    for ch in text:
        rows = GLYPHS[ch]
        for y, row in enumerate(rows):
            for dx, cell in enumerate(row):
                if cell == "#":
                    lit.append((x + dx, y))
        x += len(rows[0]) + gap
    return lit


def _number(value, low, high, default):
    """Read a number from whatever a client sent, clamped to a sane range.
    Never raises - nonsense simply falls back to the default."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:                 # NaN
        return default
    return max(low, min(high, number))


# =============================================================================
#  Message - where the text sits, moment by moment
# -----------------------------------------------------------------------------
#  mode    "static"  sit still in the middle for `hold` seconds
#          "scroll"  slide right-to-left, `repeat` times
#          "auto"    static if it fits on the display, otherwise scroll
#  speed   scroll speed in pixels per second
#  repeat  how many times a scrolling message crosses
#  hold    how long a static message stays up, in seconds
# =============================================================================
class Message:
    def __init__(self, text, screen_width=32, mode="auto", speed=None,
                 repeat=None, hold=None, gap=1):
        self.text   = clean(text)
        self.gap    = gap
        self.width  = width(self.text, gap)
        self.pixels = pixels(self.text, gap)
        self.screen = int(screen_width)
        self.speed  = _number(speed, SPEED_RANGE[0], SPEED_RANGE[1], DEFAULT_SPEED)
        self.hold   = _number(hold, HOLD_RANGE[0], HOLD_RANGE[1], DEFAULT_HOLD)
        self.repeat = int(_number(repeat, REPEAT_RANGE[0], REPEAT_RANGE[1],
                                  DEFAULT_REPEAT))

        mode = mode if mode in ("static", "scroll", "auto") else "auto"
        self.mode   = mode
        self.scroll = mode == "scroll" or (mode == "auto" and self.width > self.screen)
        self.start  = None            # set the first time update() is called

    def blank(self):
        """True when there is nothing worth putting on the display."""
        return not self.text.strip()

    def update(self, now):
        """Where the text's left edge should be at `now`, or None once the
        message is over and the clock should come back."""
        if self.start is None:
            self.start = now
        elapsed = now - self.start

        if not self.scroll:
            if elapsed >= self.hold:
                return None
            return max(0, (self.screen - self.width) // 2)

        # One crossing = off the right edge, all the way past the left one.
        span = self.screen + self.width
        travelled = elapsed * self.speed
        if travelled >= span * self.repeat:
            return None
        return int(self.screen - (travelled % span))

    def seconds(self):
        """Roughly how long this message will be on the display."""
        if not self.scroll:
            return self.hold
        return (self.screen + self.width) * self.repeat / self.speed
