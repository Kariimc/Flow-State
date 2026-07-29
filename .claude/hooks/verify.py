"""Block the end of a turn while the test suite is red.

Every rule in CLAUDE.md that has actually held was one that fails without
anyone's cooperation. Every rule written as prose has been broken - including,
in the same message where it was being discussed, a claim that a file had been
committed when it had not. The stop hook caught that; the prose did not.

So the check that keeps being skipped is enforced here instead of asked for.
A turn cannot end with a failing suite, and no promise is involved.

`test_native_standard_edit_snapshot_and_password_exclusion` needs a real
Windows clipboard, so it fails everywhere else. It is the one allowed failure
and it is allowed by name, not by count - a blanket "one failure is fine"
would wave through the next real one.
"""
import json
import os
import re
import subprocess
import sys

ALLOWED_OFF_WINDOWS = {"test_native_standard_edit_snapshot_and_password_exclusion"}
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        payload = {}
    if payload.get("stop_hook_active"):
        return 0                      # already inside the hook: do not recurse

    if not os.path.exists(os.path.join(ROOT, "test_flow_hub.py")):
        return 0                      # not this repo

    env = dict(os.environ)
    stubs = env.get("FLOW_STUBS")
    if stubs and stubs not in env.get("PYTHONPATH", ""):
        env["PYTHONPATH"] = stubs + os.pathsep + env.get("PYTHONPATH", "")

    try:
        run = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-p", "test_*.py"],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print("Could not run the test suite (%s). Run it and say so, rather "
              "than reporting work as done unverified." % exc, file=sys.stderr)
        return 2

    if run.returncode == 0:
        return 0

    broke = set(re.findall(r"^(?:FAIL|ERROR): (\w+)", run.stderr, re.M))
    unexpected = broke - ALLOWED_OFF_WINDOWS
    if not unexpected:
        return 0

    print("The test suite is failing. Do not report this work as done.\n\n"
          "Unexpected failures:\n  %s\n\n"
          "Allowed off Windows: %s\n\nTail:\n%s"
          % ("\n  ".join(sorted(unexpected)),
             ", ".join(sorted(ALLOWED_OFF_WINDOWS)),
             "\n".join(run.stderr.strip().splitlines()[-15:])),
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
