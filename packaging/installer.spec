# -*- mode: python ; coding: utf-8 -*-
"""Wrap the built program into one file Kariim can hand to anyone.

Run `flow-state.spec` first: this carries that folder inside itself as `app`,
so what ships is a single `Flow State Setup.exe` with nothing to unzip and no
Python to install beforehand.

One file rather than a folder because the whole point is a double-click. The
cost is a slower first start while Windows unpacks it, which happens once,
during an install nobody watches.
"""
import os

HERE = SPECPATH
ROOT = os.path.abspath(os.path.join(HERE, ".."))
BUILT = os.path.join(ROOT, "build", "dist", "Flow State")

if not os.path.isdir(BUILT):
    raise SystemExit(
        "Build the program first:\n"
        "    python -m PyInstaller --noconfirm --distpath build/dist "
        "--workpath build/work packaging/flow-state.spec")

# Zip the program into ONE file before embedding it. Embedded as loose files
# the installer could not unpack itself - it died extracting the largest DLL
# with "decompression resulted in return code 0". A single archive works, and
# Python opens it directly.
import shutil
ARCHIVE = os.path.join(ROOT, "build", "app")
shutil.make_archive(ARCHIVE, "zip", BUILT)
ARCHIVE += ".zip"
print("packaged the program into %s (%.0f MB)"
      % (ARCHIVE, os.path.getsize(ARCHIVE) / 1048576))

setup = Analysis(
    [os.path.join(HERE, "install.py")],
    pathex=[ROOT],
    datas=[(ARCHIVE, ".")],
    excludes=["pytest", "numpy", "PIL"],   # the installer only copies files
    noarchive=False,
)

pyz = PYZ(setup.pure)
EXE(
    pyz, setup.scripts, setup.binaries, setup.datas, [],
    name="Flow State Setup",
    console=True,                 # it prints each step; a silent installer
    upx=False,                    # looks the same as a failed one
    icon=os.path.join(HERE, "flow-state.ico"),
)
