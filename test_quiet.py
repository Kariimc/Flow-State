"""The screen belongs to Kariim, not to the test suite.

Several tests build a real Tk window. On Windows a real Tk window appears on
whatever he is looking at, jumps in front of his work, and can take his
keyboard. He said to stop it, and a promise to remember is worth nothing, so
this makes it impossible instead.

Any test class that builds a window calls `demand_screen()` in its setUp. By
default that skips the test. The test bench must explicitly set:

  * `FLOW_TESTS_MAY_USE_THE_SCREEN=1` in the environment - set deliberately, by
    a person who knows the screen is free, or by a throwaway box.

So the plain `python -m unittest` he might run while working never opens
anything. The windowed tests still run in full on the throwaway Linux box,
which is where they belong.
"""

import os
import unittest


ENV_FLAG = "FLOW_TESTS_MAY_USE_THE_SCREEN"


def screen_is_free() -> bool:
    """True only when opening a window cannot land in front of a person."""
    if os.environ.get(ENV_FLAG) == "1":
        return True
    # DISPLAY alone also names a person's real Linux desktop. Only an explicit
    # test-bench opt-in grants permission; the suite never guesses ownership.
    return False


def demand_screen():
    """Skip unless a window can be opened without interrupting anybody."""
    if not screen_is_free():
        raise unittest.SkipTest(
            "this test opens a real window; it is skipped so it cannot jump in "
            "front of you. Set %s=1 to run it, or run it on the throwaway "
            "Linux box." % ENV_FLAG
        )
