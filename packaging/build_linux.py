"""Build an offline Ubuntu 24.04 amd64 deb from a prepared Python 3.12 venv.

python packaging/build_linux.py --vendor /venv/lib/python3.12/site-packages
Requires the Moonshine and Silero models in models/. Never downloads at install.
Build staging uses hardlinks where possible to avoid duplicating native wheels.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent


def link_or_copy(source, destination):
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def build(vendor, output):
    if sys.platform != "linux" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Build on Ubuntu 24.04 with Python 3.12")
    if subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip() != "amd64":
        raise RuntimeError("This package targets amd64")
    model = ROOT / "models/sherpa-onnx-moonshine-base-en-int8"
    for name in ("encode.int8.onnx", "preprocess.onnx", "cached_decode.int8.onnx",
                 "uncached_decode.int8.onnx", "tokens.txt", "LICENSE"):
        if not (model / name).is_file():
            raise RuntimeError("Missing model file: " + name)
    if not (ROOT / "models/silero_vad.onnx").is_file():
        raise RuntimeError("Missing Silero VAD model")
    if not (ROOT / "models/SILERO_LICENSE").is_file():
        raise RuntimeError("Missing Silero model license")
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="deb-stage-", dir=output.parent) as directory:
        stage = Path(directory)
        app = stage / "usr/lib/flow-state"
        app.mkdir(parents=True)
        for name in ("flow.py", "flow_platform.py", "flow_features.py", "flow_hub.py", "flow_pill.py",
                     "flow_linux_input.py", "flow_linux_overlay.py", "dictionary.txt", "vocabulary.txt"):
            shutil.copy2(ROOT / name, app / name)
        shutil.copytree(ROOT / "assets", app / "assets", copy_function=link_or_copy,
                        ignore=shutil.ignore_patterns("__pycache__", "*.py"))
        shutil.copytree(model, app / "models" / model.name, copy_function=link_or_copy,
                        ignore=shutil.ignore_patterns("test_wavs"))
        link_or_copy(ROOT / "models/silero_vad.onnx", app / "models/silero_vad.onnx")
        shutil.copy2(ROOT / "models/SILERO_LICENSE", app / "models/SILERO_LICENSE")
        shutil.copytree(vendor, app / "vendor", copy_function=link_or_copy,
                        ignore=shutil.ignore_patterns("__pycache__", "pip", "pip-*.dist-info"))
        launcher = stage / "usr/bin/flow-state"
        launcher.parent.mkdir(parents=True)
        launcher.write_text('#!/usr/bin/python3\nimport os, sys\n'
                            'os.environ["FLOW_STATE_INSTALLED"] = "1"\n'
                            'sys.path[:0] = ["/usr/lib/flow-state", "/usr/lib/flow-state/vendor"]\n'
                            'import flow\nflow.main()\n', encoding="utf-8")
        launcher.chmod(0o755)
        desktop = stage / "usr/share/applications/flow-state.desktop"
        desktop.parent.mkdir(parents=True)
        desktop.write_text('[Desktop Entry]\nType=Application\nName=Flow State\n'
                           'Comment=Private offline dictation\nExec=/usr/bin/flow-state --hub\n'
                           'Icon=flow-state\nTerminal=false\nCategories=Utility;Accessibility;\n', encoding="utf-8")
        icon = stage / "usr/share/icons/hicolor/256x256/apps/flow-state.png"
        icon.parent.mkdir(parents=True)
        from PIL import Image
        with Image.open(ROOT / "assets/flow-icon.png") as image:
            image.resize((256, 256), Image.Resampling.LANCZOS).save(icon)
        control = stage / "DEBIAN/control"
        control.parent.mkdir()
        control.write_text('Package: flow-state\nVersion: 0.1.0~linux1\nSection: utils\nPriority: optional\n'
                           'Architecture: amd64\nMaintainer: Flow State <noreply@flow-state.local>\n'
                           'Depends: python3 (>= 3.12), python3 (<< 3.13), python3-tk, python3-numpy, '
                           'python3-pil, python3-pil.imagetk, python3-xlib, python3-evdev, python3-gi, '
                           'python3-gi-cairo, python3-pyatspi, gir1.2-gtk-3.0, libportaudio2, '
                           'pulseaudio-utils, xclip\n'
                           'Description: Offline desktop dictation (Linux preview)\n'
                           ' Bundled speech recognition with private per-user settings.\n', encoding="utf-8")
        postrm = stage / "DEBIAN/postrm"
        postrm.write_text(
            '#!/bin/sh\nset -e\n'
            'case "$1" in\n  remove|purge)\n'
            '    if [ -d /usr/lib/flow-state ]; then\n'
            '        find /usr/lib/flow-state -type d -name __pycache__ -prune '
            '-exec rm -rf -- {} +\n'
            '        find /usr/lib/flow-state -type f '
            "\\( -name '*.pyc' -o -name '*.pyo' \\) -delete\n"
            '        find /usr/lib/flow-state -depth -type d -empty -delete\n'
            '    fi\n'
            '    ;;\nesac\nexit 0\n',
            encoding="utf-8",
        )
        postrm.chmod(0o755)
        subprocess.run(["dpkg-deb", "--root-owner-group", "-Zxz", "-z1", "--build", str(stage), str(output)],
                       check=True, timeout=600)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vendor", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "build/flow-state-linux-amd64.deb")
    args = parser.parse_args()
    print(build(args.vendor.resolve(), args.output))
