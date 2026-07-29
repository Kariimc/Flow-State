"""Block the end of a turn while a project's tests are red. Any project.

The rules file carries the rules everywhere; it cannot enforce them. This
can, and it works out what to run rather than needing to be set up per repo -
because "name the project and I will add it there too" is just handing the
work back, which is one of the rules.

Detection order, first match wins. A project that matches nothing is left
alone: a hook that blocks work in repos it does not understand is worse than
no hook.

Override per project with `.claude/verify.json`:

    {"command": ["make", "test"], "allow": ["test_needs_a_real_printer"],
     "timeout": 900}
    {"skip": true}
"""
import json
import os
import re
import shutil
import subprocess
import sys

TIMEOUT = 600


def detect(root):
    """The project's test command, or None if this is not a test-shaped repo."""
    def has(*names):
        return any(os.path.exists(os.path.join(root, n)) for n in names)

    if has("pytest.ini", "tox.ini", "conftest.py") or os.path.isdir(
            os.path.join(root, "tests")):
        if shutil.which("pytest"):
            return ["pytest", "-q"]
    if any(f.startswith("test_") and f.endswith(".py")
           for f in os.listdir(root)):
        return [sys.executable, "-m", "unittest", "discover", "-p", "test_*.py"]
    if has("package.json"):
        try:
            with open(os.path.join(root, "package.json")) as handle:
                if "test" in json.load(handle).get("scripts", {}):
                    return ["npm", "test", "--silent"]
        except (OSError, ValueError):
            pass
    if has("Cargo.toml") and shutil.which("cargo"):
        return ["cargo", "test", "--quiet"]
    if has("go.mod") and shutil.which("go"):
        return ["go", "test", "./..."]
    return None


def config(root):
    path = os.path.join(root, ".claude", "verify.json")
    try:
        with open(path) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def main():
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        payload = {}
    if payload.get("stop_hook_active"):
        return 0                          # inside the hook already

    root = payload.get("cwd") or os.getcwd()
    try:
        settings = config(root)
    except OSError:
        settings = {}
    if settings.get("skip"):
        return 0

    command = settings.get("command") or detect(root)
    if not command:
        return 0                          # not a test-shaped project

    env = dict(os.environ)
    stubs = env.get("FLOW_STUBS")
    if stubs and stubs not in env.get("PYTHONPATH", ""):
        env["PYTHONPATH"] = stubs + os.pathsep + env.get("PYTHONPATH", "")

    try:
        run = subprocess.run(command, cwd=root, env=env, capture_output=True,
                             text=True,
                             timeout=settings.get("timeout", TIMEOUT))
    except subprocess.TimeoutExpired:
        print("The tests did not finish in time, so this work is unverified.\n"
              "Run them yourself and say what happened, or set a timeout or "
              "skip in .claude/verify.json. Do not report the work as done.",
              file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print("Could not run the tests (%s). Say so rather than reporting "
              "the work as done unverified." % exc, file=sys.stderr)
        return 2

    if run.returncode == 0:
        return 0

    output = (run.stderr or "") + (run.stdout or "")
    allow = set(settings.get("allow", []))
    broke = set(re.findall(r"^(?:FAIL|ERROR): (\w+)", output, re.M))
    if broke and not (broke - allow):
        return 0                          # only the failures this repo allows

    print("The tests are failing. Do not report this work as done.\n\n"
          "Ran: %s\n%s\n\nTail:\n%s"
          % (" ".join(command),
             ("Named failures: " + ", ".join(sorted(broke))) if broke else "",
             "\n".join(output.strip().splitlines()[-15:])), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
