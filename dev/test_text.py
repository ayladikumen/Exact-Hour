#!/usr/bin/env python3
# =============================================================================
#  Self-test for text_display.py  (runs on a normal PC - no hardware needed)
# -----------------------------------------------------------------------------
#  The font and the scroller are pure maths - no LEDs involved - so we can draw
#  the 32x7 display into a block of text and simply LOOK at it. That is how the
#  glyphs and the scrolling are checked here.
#
#  Run:  py dev/test_text.py   (from the repo root)
# =============================================================================

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import text_display as txt

SCREEN = 32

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


def draw(lit, offset, width=SCREEN):
    """Render lit pixels at `offset` the way the MAX7219 would, as text rows.
    Anything off the edges is clipped, exactly like main.py's blit()."""
    grid = [["."] * width for _ in range(txt.GLYPH_HEIGHT)]
    for x, y in lit:
        px = x + offset
        if 0 <= px < width:
            grid[y][px] = "#"
    return ["".join(row) for row in grid]


def show(rows):
    return "\n".join("        |{}|".format(r) for r in rows)


# =============================================================================
def test_font():
    print("\n[font]")
    shapes_ok = all(len(rows) == txt.GLYPH_HEIGHT and len(set(len(r) for r in rows)) == 1
                    for rows in txt.GLYPHS.values())
    check("every glyph is 7 rows of equal width", shapes_ok)

    missing = [ch for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 :.,!?-+/'"
               if ch not in txt.GLYPHS]
    check("the whole alphabet, digits and punctuation exist", not missing, missing)

    check("clean() upper-cases", txt.clean("hello") == "HELLO", txt.clean("hello"))
    check("clean() folds Turkish letters",
          txt.clean("Mola bitti ÇĞİÖŞÜ") == "MOLA BITTI CGIOSU", txt.clean("Mola bitti ÇĞİÖŞÜ"))
    check("clean() blanks out anything undrawable",
          txt.clean("A~B") == "A B", txt.clean("A~B"))
    check("clean() caps the length", len(txt.clean("X" * 500)) == txt.MAX_CHARS)

    # Widths: the time must still measure exactly what it always did.
    check("'05:00' is 22 px", txt.width(txt.clean("05:00")) == 22,
          txt.width(txt.clean("05:00")))
    check("the widest time '4:30:00' is 30 px, so it fits in 32",
          txt.width(txt.clean("4:30:00")) == 30, txt.width(txt.clean("4:30:00")))
    check("'BITTI' is 20 px", txt.width("BITTI") == 20, txt.width("BITTI"))

    # And the glyphs really do look like their letters.
    expected = ["#..#.###",
                "#..#..#.",
                "#..#..#.",
                "####..#.",
                "#..#..#.",
                "#..#..#.",
                "#..#.###"]
    drawn = draw(txt.pixels("HI"), 0, width=8)
    check("'HI' draws as an H and an I", drawn == expected, "\n" + show(drawn))


def test_static():
    print("\n[static]")
    msg = txt.Message("HI", SCREEN, mode="static", hold=3.0)
    check("a short message does not scroll", msg.scroll is False)

    x = msg.update(0.0)
    check("it is centred", x == (SCREEN - msg.width) // 2, x)
    check("it stays put", msg.update(1.0) == x and msg.update(2.9) == x)
    check("it ends after `hold` seconds", msg.update(3.0) is None)

    rows = draw(msg.pixels, x)
    check("it sits centred inside the 32 px display",
          rows[3] == "." * 12 + "####..#." + "." * 12, "\n" + show(rows))

    check("auto stays still when the text fits",
          txt.Message("BITTI", SCREEN).scroll is False)
    check("auto scrolls when it does not fit",
          txt.Message("TIME FOR A BREAK", SCREEN).scroll is True)
    check("blank text is nothing to show", txt.Message("   ", SCREEN).blank() is True)


def test_scroll():
    print("\n[scroll]")
    msg = txt.Message("HI", SCREEN, mode="scroll", speed=10, repeat=1)
    span = SCREEN + msg.width                      # 32 + 8 = one full crossing

    # A message's clock starts when it is first SHOWN, not when it is built -
    # so the first update() is always the starting position, whatever time it
    # is handed. Everything below primes it with update(0.0) first.
    late = txt.Message("HI", SCREEN, mode="scroll", speed=10, repeat=1)
    check("the message clock starts on the first update, not at construction",
          late.update(500.0) == SCREEN and late.update(501.0) == SCREEN - 10,
          late.update(501.0))

    check("it starts just off the right edge", msg.update(0.0) == SCREEN)
    check("it moves left at `speed` px/s", msg.update(1.0) == SCREEN - 10, msg.update(1.0))
    check("...and keeps going", msg.update(2.5) == SCREEN - 25, msg.update(2.5))
    check("it ends one full crossing later", msg.update(span / 10.0) is None)

    # Nearly off the left edge: only the tail of the text is still on screen.
    msg = txt.Message("HI", SCREEN, mode="scroll", speed=10, repeat=1)
    msg.update(0.0)
    rows = draw(msg.pixels, msg.update(3.7))       # offset = -5
    lit = sum(r.count("#") for r in rows)
    check("pixels off the left edge are clipped away",
          0 < lit < len(msg.pixels), "{} of {} lit\n{}".format(lit, len(msg.pixels),
                                                              show(rows)))
    check("nothing ever spills past the display",
          all(len(r) == SCREEN for r in rows))

    # Repeats: the same crossing, twice.
    twice = txt.Message("HI", SCREEN, mode="scroll", speed=10, repeat=2)
    twice.update(0.0)
    check("repeat 2 restarts at the right edge", twice.update(span / 10.0) == SCREEN,
          twice.update(span / 10.0))
    check("repeat 2 ends after the second crossing",
          twice.update(2 * span / 10.0) is None)

    long = txt.Message("TIME FOR A BREAK", SCREEN, speed=20)
    check("seconds() estimates how long it will take",
          abs(long.seconds() - (SCREEN + long.width) / 20.0) < 0.001, long.seconds())


def test_options():
    print("\n[options]")
    wild = txt.Message("HI", SCREEN, mode="sideways", speed=9999, repeat=-4, hold="soon")
    check("an unknown mode falls back to auto", wild.mode == "auto")
    check("speed is clamped", wild.speed == txt.SPEED_RANGE[1], wild.speed)
    check("repeat is clamped", wild.repeat == txt.REPEAT_RANGE[0], wild.repeat)
    check("nonsense hold falls back to the default",
          wild.hold == txt.DEFAULT_HOLD, wild.hold)

    check("None options use the defaults",
          txt.Message("HI", SCREEN, speed=None, hold=None).speed == txt.DEFAULT_SPEED)
    check("a text of None is simply blank", txt.Message(None, SCREEN).blank() is True)


def main():
    print("=== text_display.py self-test ===")
    test_font()
    test_static()
    test_scroll()
    test_options()
    print("\n=== {} passed, {} failed ===".format(_passed, _failed))
    return 0 if _failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
