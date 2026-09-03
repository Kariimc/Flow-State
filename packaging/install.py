"""The Flow State installer, and its own uninstaller.

Installs for one user, into their own AppData, which is the reason it never
asks for administrator rights - nothing outside the user's own files is
touched. Windows shows it in Apps & features like any other program, and
removing it there runs this same program with `--uninstall`.

Deliberately not silent: it prints each step and what it did, because an
installer that says nothing is indistinguishable from one that failed.
"""
import os
import shutil
import subprocess
import sys
import winreg

NAME = "Flow State"
KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\FlowState"
PAYLOAD = "app.zip"             # the program, as ONE file inside this exe

# One zip, not a folder of thousands of files. Carrying the program as loose
# files made a 190 MB installer that could not unpack itself: it died on
# `onnxruntime.dll` with "decompression resulted in return code 0". One large
# file it handles, and Python opens the zip itself.


def _local(*parts):
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(root, *parts)


def target():
    return _local("Programs", NAME)


def _bundled():
    """The zipped program carried inside this installer."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, PAYLOAD)


def _shortcut(path, points_at, description):
    """Make a .lnk. PowerShell owns the COM object that creates them."""
    script = (
        "$s=(New-Object -COM WScript.Shell).CreateShortcut(%s);"
        "$s.TargetPath=%s;$s.WorkingDirectory=%s;$s.Description=%s;$s.Save()"
        % (_ps(path), _ps(points_at),
           _ps(os.path.dirname(points_at)), _ps(description))
    )
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).returncode == 0


def _ps(value):
    return "'" + str(value).replace("'", "''") + "'"


def _points_into(link, folder):
    """True when this shortcut already runs the copy in `folder`."""
    script = ("(New-Object -COM WScript.Shell).CreateShortcut(%s).TargetPath"
              % _ps(link))
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    target = (result.stdout or "").strip().lower()
    return bool(target) and target.startswith(os.path.normpath(folder).lower())


def _free_name(folder, program):
    """A shortcut name that does not destroy one already there.

    Somebody running this may already have a Flow State shortcut pointing at
    a copy they run from its project folder, with all of their history beside
    it. Overwriting that would silently swap them onto an empty install.
    Their shortcut is left exactly as it is and this one takes another name."""
    plain = os.path.join(folder, "%s.lnk" % NAME)
    if not os.path.exists(plain) or _points_into(plain, os.path.dirname(program)):
        return plain
    return os.path.join(folder, "%s (installed).lnk" % NAME)


def _start_menu():
    return _local("Microsoft", "Windows", "Start Menu", "Programs")


def _desktop():
    return os.path.join(os.path.expanduser("~"), "Desktop")


def install():
    source = _bundled()
    if not (os.path.isfile(source) or os.path.isdir(source)):
        print("This installer is missing its program. Rebuild it.")
        return 1

    where = target()
    print("Installing %s" % NAME)
    print("  into        %s" % where)
    if os.path.isdir(where):
        print("  removing the previous copy first")
        shutil.rmtree(where, ignore_errors=True)
    if os.path.isdir(source):
        shutil.copytree(source, where)          # a plain folder, in testing
    else:
        import zipfile
        print("  unpacking   this takes a moment")
        os.makedirs(where, exist_ok=True)
        with zipfile.ZipFile(source) as archive:
            archive.extractall(where)
    program = os.path.join(where, "%s.exe" % NAME)
    print("  copied      %d files" % sum(len(f) for _r, _d, f in os.walk(where)))

    for folder, label in ((_desktop(), "Desktop"),
                          (_start_menu(), "Start menu")):
        os.makedirs(folder, exist_ok=True)
        link = _free_name(folder, program)
        made = _shortcut(link, program, "Local voice dictation")
        print("  %-11s %s%s" % (
            label.lower(), "created" if made else "COULD NOT CREATE",
            "" if os.path.basename(link) == "%s.lnk" % NAME
            else " as %s" % os.path.basename(link)))

    _register(where, program)
    print("\nInstalled. %s is on your Desktop and in the Start menu." % NAME)
    print("The speech models download by themselves the first time you run it.")
    return 0


def _register(where, program):
    """So it appears in Apps & features, and can be removed from there."""
    size = sum(os.path.getsize(os.path.join(r, f))
               for r, _d, fs in os.walk(where) for f in fs) // 1024
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, KEY) as key:
        for field, value in (
            ("DisplayName", NAME),
            ("DisplayIcon", program),
            ("InstallLocation", where),
            ("Publisher", "Kariim Chiles"),
            ("UninstallString", '"%s" --uninstall' % os.path.join(
                where, "%s Uninstall.exe" % NAME)),
            ("NoModify", 1), ("NoRepair", 1), ("EstimatedSize", size),
        ):
            winreg.SetValueEx(
                key, field, 0,
                winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ,
                value)
    print("  listed      in Apps & features")


def uninstall():
    where = target()
    print("Removing %s" % NAME)
    for folder in (_desktop(), _start_menu()):
        for name in ("%s.lnk" % NAME, "%s (installed).lnk" % NAME):
            link = os.path.join(folder, name)
            # Only ever remove a shortcut that runs THIS install. Anything
            # pointing elsewhere belongs to a copy we did not put there.
            if os.path.exists(link) and _points_into(link, where):
                os.remove(link)
                print("  shortcut    removed  %s" % name)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, KEY)
        print("  listing     removed")
    except OSError:
        pass
    if os.path.isdir(where):
        shutil.rmtree(where, ignore_errors=True)
        left = _sweep_up(where)
        print("  program     removed%s" % (
            "" if not left else
            "  (%d files clear when this window closes)" % left))
    mine = _local(NAME)
    print("\nRemoved. Your settings, history and recordings were kept, at:")
    print("  %s" % mine)
    print("Delete that folder yourself if you want them gone too.")
    return 0


def _removing(argv):
    """Uninstall when asked, or when this copy IS the uninstaller.

    The same program does both jobs, so the copy that ships inside the
    install folder is named `... Uninstall.exe` and needs no argument - a
    file called Uninstall that installs when double-clicked would be a trap."""
    return "--uninstall" in argv or "uninstall" in os.path.basename(
        sys.executable).lower()


def _sweep_up(where):
    """Delete what is left once this program is no longer running.

    Windows will not delete a running program, and this uninstaller lives
    inside the folder it is removing - so it and the libraries it has open
    survive their own removal. A detached command waits for this process to
    end and takes the rest. Returns how many files it was left holding."""
    left = sum(len(files) for _root, _dirs, files in os.walk(where))
    if not left:
        return 0
    subprocess.Popen(
        'cmd /c ping 127.0.0.1 -n 4 >nul & rmdir /s /q "%s"' % where,
        shell=False,
        creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                       | getattr(subprocess, "DETACHED_PROCESS", 0)),
        close_fds=True)
    return left


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    code = uninstall() if _removing(argv) else install()
    if sys.stdout and sys.stdout.isatty():
        input("\nPress Enter to close.")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
