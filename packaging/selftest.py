"""Prove a frozen build actually works, without disturbing anything.

Launching the real program to check a build is not safe on Kariim's machine:
Flow State allows one copy at a time, so a second launch hands "hub" to the
running one and throws its window over whatever he is doing. This imports
everything the program imports, checks the bundled art is present and the
user folder is writable, prints what it found, and exits. No window, no
hotkeys, no port, no tray.
"""
import os
import sys


def main():
    import flow
    import flow_pill
    import flow_features
    import flow_hub
    import flow_platform

    checks = []

    def check(name, ok, detail=""):
        checks.append((name, bool(ok), detail))

    check("frozen", getattr(sys, "frozen", False), sys.executable)
    check("platform layer resolved to Windows",
          isinstance(flow_platform.PLATFORM, flow_platform.WindowsPlatform),
          type(flow_platform.PLATFORM).__name__)
    check("program folder and user folder are separate",
          flow.APP_DIR != flow.BASE_DIR_,
          "%s vs %s" % (flow.APP_DIR, flow.BASE_DIR_))
    check("shipped art is bundled", os.path.isdir(flow.ASSETS_DIR),
          flow.ASSETS_DIR)
    check("pill art present",
          any(n.startswith("pill-") for n in
              (os.listdir(flow.ASSETS_DIR) if os.path.isdir(flow.ASSETS_DIR)
               else [])))
    check("starter word lists seeded",
          os.path.exists(os.path.join(flow.BASE_DIR_, "dictionary.txt")))

    probe = os.path.join(flow.BASE_DIR_, ".write-probe")
    try:
        with open(probe, "w", encoding="utf-8") as handle:
            handle.write("ok")
        os.remove(probe)
        check("user folder is writable", True, flow.BASE_DIR_)
    except OSError as exc:
        check("user folder is writable", False, str(exc))

    # the heavy native wheels are the ones most likely to be missed by a
    # packager, so name them individually rather than trusting one import
    for name in ("numpy", "sounddevice", "keyboard", "pyperclip",
                 "sherpa_onnx", "pystray", "PIL.Image", "faster_whisper"):
        try:
            __import__(name)
            check("import %s" % name, True)
        except Exception as exc:                       # noqa: BLE001
            check("import %s" % name, False, "%s: %s" % (type(exc).__name__, exc))

    for name, load in (("Moonshine", flow.MoonshineEngine), ("Silero", flow.create_vad)):
        try:
            load()
            check(name + " loads offline", True)
        except Exception as exc:
            check(name + " loads offline", False, str(exc))

    check("pill renders at every size",
          _renders_at_every_size(flow, flow_pill))

    width = max(len(n) for n, _o, _d in checks)
    bad = 0
    for name, ok, detail in checks:
        bad += not ok
        print("%-*s  %s  %s" % (width, name, "ok  " if ok else "FAIL", detail))
    print("\n%d checked, %d failed" % (len(checks), bad))
    return 1 if bad else 0


def _renders_at_every_size(flow, flow_pill):
    """The art is re-sliced per size, so a bad bundle shows up here first."""
    try:
        for size in flow.PILL_SIZES.values():
            if flow_pill.pill_layout(*size)[0] is None:
                return False
        return True
    except Exception:                                  # noqa: BLE001
        return False


if __name__ == "__main__":
    raise SystemExit(main())
