"""Run tests on a private X server inside a throwaway Linux container.

Usage: dbus-run-session -- python tools/linux_test_session.py [unittest args]
Requires Xvfb, openbox, python-xlib, PyGObject and the AT-SPI session service.
Only this process's desktop is used. Child processes have bounded lifetimes.
"""
import os
from pathlib import Path
import select
import subprocess
import sys


def main():
    if not sys.platform.startswith("linux") or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        raise SystemExit("Use dbus-run-session in a throwaway Linux container")
    from gi.repository import Gio
    children = []
    try:
        # Xvfb chooses a free display; stdout carries only its display number.
        server = subprocess.Popen(
            ["Xvfb", "-displayfd", "1", "-screen", "0", "1280x900x24", "-nolisten", "tcp"],
            stdout=subprocess.PIPE, text=True,
        )
        children.append(server)
        if not select.select([server.stdout], [], [], 10)[0]:
            raise RuntimeError("Private X server did not start")
        number = server.stdout.readline().strip()
        if not number.isdigit():
            raise RuntimeError("Private X server did not return a display number")
        env = {**os.environ, "DISPLAY": ":" + number, "FLOW_TESTS_MAY_USE_THE_SCREEN": "1"}
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        result = bus.call_sync(
            "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress",
            None, None, Gio.DBusCallFlags.NONE, 5000, None,
        )
        env["AT_SPI_BUS_ADDRESS"] = result.unpack()[0]
        manager = subprocess.Popen(["openbox"], env=env, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL)
        children.append(manager)
        compositor = subprocess.Popen(["picom", "--backend", "xrender"], env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        children.append(compositor)
        return subprocess.run(
            [sys.executable, "-c",
             "import faulthandler, unittest; faulthandler.dump_traceback_later(120); "
             "unittest.main(module=None)", *(sys.argv[1:] or ["-v"])],
            cwd=Path(__file__).resolve().parent.parent, env=env, timeout=300,
        ).returncode
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=3)
            if child.stdout:
                child.stdout.close()


if __name__ == "__main__":
    raise SystemExit(main())
