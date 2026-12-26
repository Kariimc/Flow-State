# -*- mode: python ; coding: utf-8 -*-
"""One folder holding Flow State, its check program, and the shipped art.

Two programs share one bundle: `Flow State.exe`, which is the app with no
console, and `Flow State Check.exe`, a console program that proves the bundle
imports and can write, without opening a window or taking the single-instance
port. They are merged so the shared libraries are packaged once.

Include the same offline Moonshine and Silero files as the Ubuntu package.
Only the named model and license files may ship from the local models folder.
"""
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

SHIPPED = [
    (os.path.join(ROOT, "assets"), "assets"),
    (os.path.join(ROOT, "dictionary.txt"), "."),
    (os.path.join(ROOT, "vocabulary.txt"), "."),
]

MOONSHINE = "sherpa-onnx-moonshine-base-en-int8"
for folder, names in (
    (MOONSHINE, ("preprocess.onnx", "encode.int8.onnx", "cached_decode.int8.onnx",
                 "uncached_decode.int8.onnx", "tokens.txt", "LICENSE")),
    ("", ("silero_vad.onnx", "SILERO_LICENSE")),
):
    for name in names:
        destination = os.path.normpath(os.path.join("models", folder))
        source = os.path.join(ROOT, destination, name)
        if not os.path.isfile(source) or not os.path.getsize(source):
            raise RuntimeError("Missing or empty offline model file: " + source)
        SHIPPED.append((source, destination))

HIDDEN = [
    "pystray._win32",          # picked at runtime, so the packager cannot see it
    "PIL._tkinter_finder",
    "sherpa_onnx",
    "sounddevice",
]

app = Analysis(
    [os.path.join(ROOT, "flow.py")],
    pathex=[ROOT],
    datas=SHIPPED,
    hiddenimports=HIDDEN,
    excludes=["pytest", "unittest"],
    noarchive=False,
)
check = Analysis(
    [os.path.join(SPECPATH, "selftest.py")],
    pathex=[ROOT],
    datas=SHIPPED,
    hiddenimports=HIDDEN,
    excludes=["pytest"],
    noarchive=False,
)

remover = Analysis(
    [os.path.join(SPECPATH, "install.py")],
    pathex=[ROOT],
    excludes=["pytest"],
    noarchive=False,
)

MERGE((app, "flow", "flow"), (check, "selftest", "selftest"),
      (remover, "install", "install"))

app_pyz = PYZ(app.pure)
app_exe = EXE(
    app_pyz, app.scripts, [],
    exclude_binaries=True,
    name="Flow State",
    console=False,                 # no console window, ever
    icon=os.path.join(SPECPATH, "flow-state.ico"),
)

check_pyz = PYZ(check.pure)
check_exe = EXE(
    check_pyz, check.scripts, [],
    exclude_binaries=True,
    name="Flow State Check",
    console=True,                  # its whole job is to print what it found
)

remover_pyz = PYZ(remover.pure)
remover_exe = EXE(
    remover_pyz, remover.scripts, [],
    exclude_binaries=True,
    name="Flow State Uninstall",
    console=True,                  # it reports what it removed
    icon=os.path.join(SPECPATH, "flow-state.ico"),
)

COLLECT(
    app_exe, app.binaries, app.datas,
    check_exe, check.binaries, check.datas,
    remover_exe, remover.binaries, remover.datas,
    name="Flow State",
)
