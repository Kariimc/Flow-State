"""Flow State - the platform layer.

Every call only one operating system can answer lives behind ``Platform``.
``flow.py`` and ``flow_hub.py`` talk to this interface and never to ``ctypes``,
``winreg``, ``winsound`` or the raw input backend, so bringing up a second
operating system is a new subclass here rather than an edit spread across
thirty call sites.

The Windows implementation was moved here unchanged:
the same constants, the same order, the same swallowed exceptions. Behaviour on
Windows must be identical to the version before this file existed.

The base class answers every question with the safe "cannot" value that the
Windows code already returned when its own API call failed - an empty window
record, ``None`` for the clipboard counter, ``False`` for autostart. That keeps
an unimplemented platform behaving like a Windows machine whose API refused,
which the callers already handle, instead of raising out of a hotkey thread.
"""

import os
import sys
import threading
import time


EMPTY_WINDOW = {"hwnd": 0, "process": "", "title": ""}
HOLD_THRESHOLD = 0.5  # Decide a shared shortcut and a walkie-talkie hold together.


class Platform:
    """What Flow State needs from an operating system."""

    name = "unknown"

    # ---- windows and their identity

    def create_overlay_root(self, master=None):
        import tkinter as tk
        return tk.Toplevel(master) if master is not None else tk.Tk()

    def active_window_handle(self) -> int:
        return 0

    def window_info(self, hwnd: int) -> dict:
        return {"hwnd": int(hwnd or 0), "process": "", "title": ""}

    def is_window(self, hwnd: int) -> bool:
        return False

    def visible_window_handles(self) -> list:
        return []

    def focus_window(self, hwnd: int) -> bool:
        return False

    def window_dpi(self, hwnd: int) -> int | None:
        return None

    def work_area(self) -> tuple | None:
        """Screen rectangle minus the taskbar, or None if unknown."""
        return None

    # ---- the read-only field reader the accuracy watcher uses

    def send_message_timeout(self, hwnd: int, message: int,
                             wparam=0, lparam=0) -> int | None:
        return None

    def edit_snapshot(self, window: int, control: int) -> dict | None:
        return None

    def focused_edit_snapshot(self) -> dict | None:
        return None

    # ---- clipboard

    def clipboard_sequence(self) -> int | None:
        return None

    # ---- text injection and global hotkeys

    # The `keyboard` library is imported inside each call, never at the top of
    # this file. Importing it at module level makes this module unimportable on
    # any machine that does not have it, which is every Linux box that has not
    # installed it, and a platform layer that cannot be imported off Windows
    # defeats the point of having one. Caught by running this on a Linux box
    # rather than by reasoning about it.

    @staticmethod
    def _backend():
        import keyboard

        return keyboard

    def send_keys(self, combo: str) -> None:
        self._backend().send(combo)

    def write_keys(self, text: str, delay: float) -> None:
        self._backend().write(text, delay=delay)

    def is_pressed(self, key: str) -> bool:
        return self._backend().is_pressed(key)

    def add_hotkey(self, combo: str, callback):
        return self._backend().add_hotkey(combo, callback)

    def on_press_key(self, key: str, callback, suppress: bool = False):
        return self._backend().on_press_key(key, callback, suppress=suppress)

    def on_release_key(self, key: str, callback, suppress: bool = False):
        return self._backend().on_release_key(key, callback, suppress=suppress)

    def hook_keyboard(self, callback):
        return self._backend().hook(callback)

    # ---- autostart

    def get_autostart(self, app_name: str) -> bool:
        return False

    def set_autostart(self, app_name: str, on: bool, command: str) -> None:
        return None

    # ---- sound cues

    def play_cue(self, path: str) -> None:
        return None

    def play_wav(self, path: str) -> None:
        return None

    # ---- process and overlay chrome

    def set_dpi_awareness(self) -> None:
        return None

    def make_overlay_passive(self, root) -> None:
        """Stop the overlay taking focus from the window being dictated into."""
        return None


class WindowsPlatform(Platform):
    """The Windows implementation, moved verbatim out of flow.py."""

    name = "windows"

    def __init__(self):
        import ctypes
        import winsound
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        self.winsound = winsound

        class _GUITHREADINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("hwndActive", wintypes.HWND),
                ("hwndFocus", wintypes.HWND),
                ("hwndCapture", wintypes.HWND),
                ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND),
                ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT),
            ]

        self._GUITHREADINFO = _GUITHREADINFO

    # ---- windows and their identity

    def active_window_handle(self) -> int:
        try:
            hwnd = self.ctypes.windll.user32.GetForegroundWindow()
        except Exception:
            return 0
        return int(hwnd or 0)

    def window_info(self, hwnd: int) -> dict:
        ctypes = self.ctypes
        info = {"hwnd": int(hwnd or 0), "process": "", "title": ""}
        if not hwnd:
            return info
        try:
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length:
                title = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, title, length + 1)
                info["title"] = title.value
            pid = ctypes.c_ulong()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
            if not handle:
                return info
            try:
                size = ctypes.c_ulong(1024)
                buf = ctypes.create_unicode_buffer(size.value)
                if ctypes.windll.kernel32.QueryFullProcessImageNameW(
                    handle, 0, buf, ctypes.byref(size)
                ):
                    info["process"] = os.path.basename(buf.value)
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass
        return info

    def is_window(self, hwnd: int) -> bool:
        try:
            return bool(self.ctypes.windll.user32.IsWindow(hwnd))
        except Exception:
            return False

    def visible_window_handles(self) -> list:
        """Every visible top-level window, newest enumeration order preserved."""
        ctypes = self.ctypes
        handles = []
        callback_type = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p
        )

        @callback_type
        def collect(hwnd, _data):
            try:
                if ctypes.windll.user32.IsWindowVisible(hwnd):
                    handles.append(int(hwnd))
            except Exception:
                pass
            return True

        try:
            ctypes.windll.user32.EnumWindows(collect, 0)
        except Exception:
            return []
        return handles

    def focus_window(self, hwnd: int) -> bool:
        try:
            self.ctypes.windll.user32.ShowWindow(hwnd, 9)
            return bool(self.ctypes.windll.user32.SetForegroundWindow(hwnd))
        except Exception:
            return False

    def window_dpi(self, hwnd: int) -> int | None:
        ctypes = self.ctypes
        try:
            user32 = ctypes.windll.user32
            if hasattr(user32, "GetDpiForWindow"):
                dpi = user32.GetDpiForWindow(hwnd)
                if dpi:
                    return int(dpi)
            gdi32, LOGPIXELSX = ctypes.windll.gdi32, 88
            hdc = user32.GetDC(hwnd)
            if not hdc:
                return None
            try:
                return int(gdi32.GetDeviceCaps(hdc, LOGPIXELSX))
            finally:
                user32.ReleaseDC(hwnd, hdc)
        except Exception:
            return None

    def work_area(self) -> tuple | None:
        ctypes = self.ctypes

        class RECT(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                        ("r", ctypes.c_long), ("b", ctypes.c_long)]

        rect = RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0,
                                                      ctypes.byref(rect), 0):
            return rect.l, rect.t, rect.r, rect.b
        return None

    # ---- the read-only field reader the accuracy watcher uses

    def send_message_timeout(self, hwnd: int, message: int,
                             wparam=0, lparam=0) -> int | None:
        ctypes, wintypes = self.ctypes, self.wintypes
        result = ctypes.c_size_t()
        try:
            sender = ctypes.windll.user32.SendMessageTimeoutW
            sender.argtypes = [
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
                wintypes.UINT,
                wintypes.UINT,
                ctypes.POINTER(ctypes.c_size_t),
            ]
            sender.restype = wintypes.LPARAM
            sent = sender(
                hwnd,
                message,
                wparam,
                lparam,
                0x0002,
                100,
                ctypes.byref(result),
            )
        except Exception:
            return None
        return int(result.value) if sent else None

    def _is_password_edit(self, control: int) -> bool:
        ctypes = self.ctypes
        try:
            getter = getattr(
                ctypes.windll.user32,
                "GetWindowLongPtrW",
                ctypes.windll.user32.GetWindowLongW,
            )
            if int(getter(control, -16) or 0) & 0x0020:
                return True
        except Exception:
            return True
        password_char = self.send_message_timeout(control, 0x00D2)
        return password_char is None or bool(password_char)

    def edit_snapshot(self, window: int, control: int) -> dict | None:
        ctypes = self.ctypes
        try:
            user32 = ctypes.windll.user32
            class_name = ctypes.create_unicode_buffer(96)
            if not control or not user32.GetClassNameW(
                    control, class_name, len(class_name)):
                return None
            if ("edit" not in class_name.value.casefold()
                    or self._is_password_edit(control)):
                return None
            length = self.send_message_timeout(control, 0x000E)
            if length is None or length < 0 or length > 60000:
                return None
            value = ctypes.create_unicode_buffer(length + 1)
            if self.send_message_timeout(
                control, 0x000D, length + 1, ctypes.addressof(value)
            ) is None:
                return None
            selection = self.send_message_timeout(control, 0x00B0)
            if selection is None:
                return None
            return {
                "window": int(window or 0),
                "control": int(control or 0),
                "text": value.value,
                "selection_start": selection & 0xFFFF,
                "selection_end": (selection >> 16) & 0xFFFF,
            }
        except Exception:
            return None

    def focused_edit_snapshot(self) -> dict | None:
        ctypes = self.ctypes
        try:
            user32 = ctypes.windll.user32
            window = int(user32.GetForegroundWindow() or 0)
            thread_id = int(user32.GetWindowThreadProcessId(window, 0) or 0)
            info = self._GUITHREADINFO()
            info.cbSize = ctypes.sizeof(info)
            if not window or not thread_id or not user32.GetGUIThreadInfo(
                thread_id, ctypes.byref(info)
            ):
                return None
            return self.edit_snapshot(window, int(info.hwndFocus or 0))
        except Exception:
            return None

    # ---- clipboard

    def clipboard_sequence(self) -> int | None:
        try:
            return int(self.ctypes.windll.user32.GetClipboardSequenceNumber())
        except Exception:
            return None

    # ---- autostart

    RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

    def get_autostart(self, app_name: str) -> bool:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.RUN_KEY) as k:
                winreg.QueryValueEx(k, app_name)
            return True
        except OSError:
            return False

    def set_autostart(self, app_name: str, on: bool, command: str) -> None:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, app_name, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(k, app_name)
                except OSError:
                    pass

    # ---- sound cues

    def play_cue(self, path: str) -> None:
        winsound = self.winsound
        flags = (winsound.SND_FILENAME | winsound.SND_ASYNC
                 | winsound.SND_NODEFAULT)
        winsound.PlaySound(path, flags)  # async: returns immediately

    def play_wav(self, path: str) -> None:
        winsound = self.winsound
        winsound.PlaySound(
            path, winsound.SND_FILENAME | winsound.SND_ASYNC
        )

    # ---- process and overlay chrome

    def set_dpi_awareness(self) -> None:
        try:  # per-monitor: crisp pixels, correct overlay placement
            self.ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

    def make_overlay_passive(self, root) -> None:
        ctypes = self.ctypes
        try:
            hwnd = (ctypes.windll.user32.GetParent(root.winfo_id())
                    or root.winfo_id())
            GWL_EXSTYLE = -20
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(
                hwnd, GWL_EXSTYLE, style | 0x08000000 | 0x00000080
            )  # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        except Exception:
            pass



class LinuxX11Platform(Platform):
    """X11. Every piece is optional and says so.

    Windows answers all of this through one library that is always present.
    X11 does not: window identity is python-xlib, synthetic keys are the XTEST
    extension, global hotkeys prefer XInput2 with readable evdev as a fallback,
    and reading a text field is AT-SPI2 and needs the accessibility bus running.
    Any of those can be missing on a perfectly working desktop.

    Optional readers return an unavailable result. Required input and delivery
    dependencies raise, so startup fails visibly or speech enters the retry
    queue instead of being falsely reported delivered. `missing` also records
    unavailable optional capabilities for diagnostics.
    """

    name = "linux-x11"
    _accessibility_lock = threading.Lock()

    _ATOMS = (
        "_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST", "_NET_WM_PID", "_NET_WM_NAME",
        "_NET_WORKAREA", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_DOCK",
        "UTF8_STRING", "RESOURCE_MANAGER", "ATOM",
    )

    def __init__(self):
        self.missing = []
        self._display = None
        self._root = None
        self._atom = {}
        self._xtest = None
        self._hotkeys = []
        self._hotkey_lock = threading.Lock()
        self._pending_hotkey = None
        self._held_prefix = None
        self.hotkey_pressed_at = None
        self._evdev_threads = []
        self._input_monitor = None
        self._clipboard_seq = 0
        self._clipboard_display = None
        self._clipboard_lock = threading.Lock()
        self._typing_lock = threading.Lock()
        self._owned_keycodes = {}
        self._typing_cleanup_registered = False
        self._player = None
        self._setup_display()
        self._setup_sound()

    # ---- wiring

    def create_overlay_root(self, master=None):
        from flow_linux_overlay import LinuxOverlayRoot
        return LinuxOverlayRoot(master)

    def _setup_display(self):
        try:
            from Xlib import X, XK, display
            from Xlib.ext import xtest
        except ImportError:
            self.missing.append(
                "python-xlib, for window identity and synthetic keys: "
                "pip install python-xlib"
            )
            return
        try:
            self._display = display.Display()
        except Exception as exc:
            self.missing.append("no X display (%s)" % exc)
            self._display = None
            return
        self._X, self._XK, self._xtest = X, XK, xtest
        self._root = self._display.screen().root
        for name in self._ATOMS:
            try:
                self._atom[name] = self._display.intern_atom(name)
            except Exception:
                self._atom[name] = None
        try:
            has_xtest = self._display.has_extension("XTEST")
        except Exception:
            has_xtest = False
        if not has_xtest:
            self.missing.append("the XTEST extension, for synthetic keys")
            self._xtest = None
        self._setup_clipboard()

    def _setup_clipboard(self):
        """Listen to selection writes, including a new copy by the same owner."""
        # On an X11 session the clipboard must be the X selection. Pyperclip
        # otherwise chooses Windows when a Linux container shares a WSL kernel.
        import pyperclip
        pyperclip.set_clipboard("xclip")
        connection = None
        try:
            from Xlib import display
            from Xlib.ext import xfixes

            connection = display.Display()
            if not connection.has_extension("XFIXES"):
                raise RuntimeError("XFIXES is unavailable")
            connection.xfixes_query_version()
            selection = connection.intern_atom("CLIPBOARD")
            connection.xfixes_select_selection_input(
                connection.screen().root, selection,
                xfixes.XFixesSetSelectionOwnerNotifyMask
                | xfixes.XFixesSelectionWindowDestroyNotifyMask
                | xfixes.XFixesSelectionClientCloseNotifyMask,
            )
            connection.sync()
            self._clipboard_display = connection
        except Exception as exc:
            if connection is not None:
                connection.close()
            self.missing.append("clipboard change monitoring unavailable: %s" % exc)

    def _setup_sound(self):
        import shutil

        for player, args in (("paplay", []), ("aplay", ["-q"]),
                             ("ffplay", ["-nodisp", "-autoexit",
                                         "-loglevel", "quiet"])):
            if shutil.which(player):
                self._player = (player, args)
                return
        self.missing.append(
            "a sound player: install pulseaudio-utils or alsa-utils"
        )

    def _prop(self, window, atom_name):
        """One window property, or None. Never raises."""
        atom = self._atom.get(atom_name)
        if self._display is None or window is None or atom is None:
            return None
        try:
            prop = window.get_full_property(atom, self._X.AnyPropertyType)
        except Exception:
            return None
        return prop.value if prop else None

    def _window(self, hwnd: int):
        if self._display is None:
            return None
        try:
            return self._display.create_resource_object("window", int(hwnd))
        except Exception:
            return None

    # ---- windows and their identity

    def active_window_handle(self) -> int:
        if self._display is None:
            return 0
        value = self._prop(self._root, "_NET_ACTIVE_WINDOW")
        if value:
            return int(value[0])
        try:  # no window manager, or one that does not set the hint
            return int(self._display.get_input_focus().focus.id)
        except Exception:
            return 0

    def _top_level(self, window):
        """Climb to the window the window manager manages.

        The focused window is usually a child that owns no title and no pid, so
        reading identity straight off it returns nothing. Windows hands back the
        top level already; here it has to be walked to.
        """
        seen = 0
        while window is not None and seen < 16:
            if self._prop(window, "_NET_WM_PID") is not None:
                return window
            try:
                parent = window.query_tree().parent
            except Exception:
                return window
            if parent is None or self._root is None or parent.id == self._root.id:
                return window
            window, seen = parent, seen + 1
        return window

    def window_info(self, hwnd: int) -> dict:
        info = {"hwnd": int(hwnd or 0), "process": "", "title": ""}
        if not hwnd or self._display is None:
            return info
        window = self._window(hwnd)
        if window is None:
            return info
        window = self._top_level(window) or window
        title = self._prop(window, "_NET_WM_NAME")
        if title is None:
            try:
                title = window.get_wm_name()
            except Exception:
                title = None
        if isinstance(title, bytes):
            title = title.decode("utf-8", "replace")
        if title:
            info["title"] = str(title)
        pid = self._prop(window, "_NET_WM_PID")
        if pid:
            info["process"] = self._process_name(int(pid[0]))
        return info

    @staticmethod
    def _process_name(pid: int) -> str:
        """The executable's own name, matching what Windows reports.

        `/proc/<pid>/exe` is the real binary; `comm` truncates at fifteen
        characters and is only the fallback. Profiles match on this string, so
        a truncated name would silently choose the wrong profile.
        """
        try:
            return os.path.basename(os.readlink("/proc/%d/exe" % pid))
        except OSError:
            pass
        try:
            with open("/proc/%d/comm" % pid, encoding="utf-8") as handle:
                return handle.read().strip()
        except OSError:
            return ""

    def is_window(self, hwnd: int) -> bool:
        window = self._window(hwnd)
        if window is None:
            return False
        try:
            window.get_attributes()
            return True
        except Exception:
            return False

    def visible_window_handles(self) -> list:
        if self._display is None:
            return []
        value = self._prop(self._root, "_NET_CLIENT_LIST")
        if not value:
            return []
        handles = []
        for raw in value:
            window = self._window(int(raw))
            if window is None:
                continue
            try:
                if window.get_attributes().map_state == self._X.IsViewable:
                    handles.append(int(raw))
            except Exception:
                pass
        return handles

    def focus_window(self, hwnd: int) -> bool:
        if self._display is None:
            return False
        window = self._window(hwnd)
        atom = self._atom.get("_NET_ACTIVE_WINDOW")
        if window is None or atom is None:
            return False
        try:
            from Xlib import protocol

            event = protocol.event.ClientMessage(
                window=window, client_type=atom, data=(32, [2, 0, 0, 0, 0])
            )
            mask = (self._X.SubstructureRedirectMask
                    | self._X.SubstructureNotifyMask)
            self._root.send_event(event, event_mask=mask)
            window.configure(stack_mode=self._X.Above)
            self._display.sync()
        except Exception:
            return False
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            if self.active_window_handle() == int(hwnd):
                return True
            time.sleep(0.01)
        return False

    def window_dpi(self, hwnd: int) -> int | None:
        """Xft.dpi first, because it is what the user actually chose.

        Working DPI out from the screen's reported millimetres is the obvious
        route and it is wrong on most machines: many drivers report a made-up
        physical size. The X resource is the setting the desktop honours.
        """
        value = self._prop(self._root, "RESOURCE_MANAGER")
        if not value:
            return None
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        for line in str(value).splitlines():
            if line.startswith("Xft.dpi:"):
                try:
                    return int(float(line.split(":", 1)[1].strip()))
                except ValueError:
                    return None
        return None

    def work_area(self) -> tuple | None:
        value = self._prop(self._root, "_NET_WORKAREA")
        if not value or len(value) < 4:
            return None
        x, y, width, height = (int(v) for v in value[:4])
        return x, y, x + width, y + height

    # ---- the read-only field reader the accuracy watcher uses

    def focused_edit_snapshot(self) -> dict | None:
        # AT-SPI initializes process-global native state. Concurrent first reads
        # from overlapping correction workers can abort the entire interpreter.
        with self._accessibility_lock:
            return self._read_focused_edit_snapshot()

    def _read_focused_edit_snapshot(self) -> dict | None:
        """AT-SPI2. Read only, and never a password field.

        The Windows version refuses anything carrying the password style. The
        equivalent here is the password state, and the same rule holds: if it
        cannot be shown NOT to be a password field, nothing is read.
        """
        # libatspi can abort the process (not raise Python) without a session
        # bus. A missing optional reader must never terminate dictation.
        if not self._accessibility_bus_ready():
            return None
        window = self.active_window_handle()
        if not window:
            return None
        try:
            import pyatspi
        except ImportError:
            return None
        try:
            desktop = pyatspi.Registry.getDesktop(0)
        except Exception:
            return None
        focused = self._focused_accessible(desktop)
        if focused is None:
            return None
        try:
            # Passwords are an AT-SPI role, not a state. Refuse before queryText.
            if focused.getRole() == pyatspi.ROLE_PASSWORD_TEXT:
                return None
            states = focused.getState()
            for name in ("STATE_PASSWORD_TEXT", "STATE_PASSWORD"):
                state = getattr(pyatspi, name, None)
                if state is not None and states.contains(state):
                    return None
            if not states.contains(pyatspi.STATE_EDITABLE):
                return None
            text = focused.queryText()
            if not 0 <= text.characterCount <= 60000:
                return None
            body = text.getText(0, text.characterCount)
            caret = int(text.caretOffset)
            start, end = (text.getSelection(0) if text.getNSelections()
                          else (caret, caret))
            # Object identity is stable across AT-SPI proxy refreshes and changes
            # between fields in the same app. Zero silently joined two fields.
            control = (focused.app.bus_name, focused.path)
            if (self.active_window_handle() != window
                    or not focused.getState().contains(pyatspi.STATE_FOCUSED)):
                return None
        except Exception:
            return None
        return {
            "window": window,
            "control": control,
            "text": body,
            "selection_start": int(start),
            "selection_end": int(end),
        }

    @staticmethod
    def _accessibility_bus_ready():
        if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            return False
        try:
            from gi.repository import Gio
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus",
                          "GetAddress", None, None, Gio.DBusCallFlags.NONE, 500, None)
            return True
        except Exception:
            return False

    @staticmethod
    def _focused_accessible(node, depth: int = 0):
        try:
            import pyatspi
        except ImportError:
            return None
        if depth > 12 or node is None:
            return None
        try:
            if node.getRole() == pyatspi.ROLE_PASSWORD_TEXT:
                return None
            if node.getState().contains(pyatspi.STATE_FOCUSED):
                try:
                    node.queryText()
                    return node
                except Exception:
                    pass
            count = node.childCount
        except Exception:
            return None
        for index in range(count):
            try:
                child = node.getChildAtIndex(index)
            except Exception:
                continue
            found = LinuxX11Platform._focused_accessible(child, depth + 1)
            if found is not None:
                return found
        return None

    # ---- clipboard

    def clipboard_sequence(self) -> int | None:
        """Count XFixes selection notifications on a dedicated connection."""
        if self._clipboard_display is None:
            return None
        with self._clipboard_lock:
            try:
                self._clipboard_display.sync()
                # Drain a fixed snapshot, so an external copy loop cannot hang us.
                for _ in range(self._clipboard_display.pending_events()):
                    self._clipboard_display.next_event()
                    self._clipboard_seq += 1
                return self._clipboard_seq
            except Exception:
                return None

    # ---- text injection

    _KEY_NAMES = {
        "ctrl": "Control_L", "control": "Control_L", "alt": "Alt_L",
        "shift": "Shift_L", "windows": "Super_L", "win": "Super_L",
        "super": "Super_L", "cmd": "Super_L", "esc": "Escape",
        "escape": "Escape", "enter": "Return", "return": "Return",
        "tab": "Tab", "space": "space", "backspace": "BackSpace",
        "delete": "Delete", "insert": "Insert", "home": "Home",
        "end": "End", "up": "Up", "down": "Down", "left": "Left",
        "right": "Right",
    }

    def _code(self, name: str) -> int:
        if self._display is None:
            return 0
        keysym = self._XK.string_to_keysym(
            self._KEY_NAMES.get(str(name).lower(), str(name))
        )
        if not keysym:
            return 0
        return int(self._display.keysym_to_keycode(keysym) or 0)

    def send_keys(self, combo: str) -> None:
        if self._xtest is None or self._display is None:
            raise RuntimeError("X11 key delivery requires a display and XTEST")
        parts = [p.strip() for p in str(combo).split("+") if p.strip()]
        codes = [self._code(p) for p in parts]
        if not parts or not all(codes):
            raise ValueError("Unmapped X11 shortcut: %s" % combo)
        self._send_keycodes(codes)

    def _send_keycodes(self, codes):
        pressed = []
        failure = None
        try:
            for code in codes:
                pressed.append(code)
                self._xtest.fake_input(self._display, self._X.KeyPress, code)
        except Exception as exc:
            failure = exc
        finally:
            for code in reversed(pressed):
                release_error = None
                for attempt in range(2):
                    try:
                        self._xtest.fake_input(self._display, self._X.KeyRelease, code)
                        release_error = None
                        break
                    except Exception as exc:
                        release_error = exc
                failure = failure or release_error
            try:
                self._display.sync()
            except Exception as exc:
                failure = failure or exc
        if failure is not None:
            raise failure

    def write_keys(self, text: str, delay: float) -> None:
        """Keep borrowed Unicode keycodes stable until graceful process exit.

        Remapping one scratch key after every character races slow clients:
        they can look up the next character's map for the previous key event.
        Refuse the whole payload if unused codes cannot hold its missing symbols.
        """
        if not text:
            return
        if self._xtest is None or self._display is None:
            raise RuntimeError("X11 text delivery requires a display and XTEST")
        if any(ord(c) < 32 or 127 <= ord(c) < 160
               or 0xd800 <= ord(c) <= 0xdfff for c in str(text)):
            raise ValueError("Text contains unsupported control characters")
        symbols = [ord(c) if ord(c) < 256 else 0x01000000 | ord(c)
                   for c in str(text)]
        with self._typing_lock:
            if self._root.query_pointer().mask & self._X.LockMask:
                raise RuntimeError("Direct typing requires Caps Lock off; use paste")
            first = self._display.display.info.min_keycode
            count = self._display.display.info.max_keycode - first + 1
            mapping = [list(row) for row in self._display.get_keyboard_mapping(first, count)]
            for code, (_, owned) in self._owned_keycodes.items():
                if mapping[code - first] != owned:
                    raise RuntimeError("Keyboard layout changed during Flow typing; use paste")
            available = {}
            spare = []
            for offset, row in enumerate(mapping):
                code = first + offset
                if not any(row):
                    spare.append(code)
                for level, symbol in enumerate(row[:2]):
                    if symbol:
                        available.setdefault(symbol, (code, level))
            missing = list(dict.fromkeys(s for s in symbols if s not in available))
            if len(missing) > len(spare):
                raise RuntimeError("Not enough unused X11 keycodes for this text; use paste")
            shift = self._code("shift")
            if not shift and any(available.get(s, (0, 0))[1] for s in symbols):
                raise RuntimeError("No Shift key is mapped for text delivery")
            for symbol, code in zip(missing, spare):
                original = mapping[code - first]
                self._display.change_keyboard_mapping(code, [[symbol] * len(original)])
                self._display.sync()
                owned = list(self._display.get_keyboard_mapping(code, 1)[0])
                self._owned_keycodes[code] = (original, owned)
                mapping[code - first] = owned
                available[symbol] = (code, 0)
                if not self._typing_cleanup_registered:
                    import atexit
                    atexit.register(self._restore_text_keycodes)
                    self._typing_cleanup_registered = True
            for symbol in symbols:
                code, level = available[symbol]
                if list(self._display.get_keyboard_mapping(code, 1)[0]) != mapping[code - first]:
                    raise RuntimeError("Keyboard layout changed during Flow typing")
                self._send_keycodes([shift, code] if level else [code])
                if delay:
                    time.sleep(delay)

    def _restore_text_keycodes(self):
        """Release only mappings still owned by Flow; preserve external edits."""
        with self._typing_lock:
            for code, (original, owned) in self._owned_keycodes.items():
                try:
                    if list(self._display.get_keyboard_mapping(code, 1)[0]) == owned:
                        self._display.change_keyboard_mapping(code, [original])
                        self._display.sync()
                except Exception:
                    pass  # X may already have closed during process shutdown.
            self._owned_keycodes.clear()

    def is_pressed(self, key: str) -> bool:
        if self._display is None:
            return False
        code = self._code(key)
        if not code:
            return False
        try:
            keymap = self._display.query_keymap()
        except Exception:
            return False
        return bool(keymap[code // 8] & (1 << (code % 8)))

    # ---- global hotkeys

    def _require_evdev(self):
        try:
            import evdev
        except ImportError:
            if not any("evdev" in note for note in self.missing):
                self.missing.append(
                    "evdev, for global hotkeys: pip install evdev, and the "
                    "user must be in the `input` group"
                )
            return None
        return evdev

    def add_hotkey(self, combo: str, callback):
        """Global hotkeys through XInput2, with readable evdev as fallback.

        `XGrabKey` is lost while another client holds a grab, such as an open
        menu. XInput2 keeps observing the X11 session without device-file
        permission. If XInput2 is unavailable, evdev requires readable input
        devices; registration fails visibly when neither route is available.
        """
        return self._register(combo, callback, "hotkey")

    def on_press_key(self, key: str, callback, suppress: bool = False):
        if suppress:
            raise RuntimeError("X11 single-key suppression is not available; use a modifier chord")
        return self._register(key, callback, "press")

    def on_release_key(self, key: str, callback, suppress: bool = False):
        if suppress:
            raise RuntimeError("X11 single-key suppression is not available; use a modifier chord")
        return self._register(key, callback, "release")

    def hook_keyboard(self, callback):
        return self._register(None, callback, "hook")

    def _register(self, combo, callback, kind):
        if self._display is None or self._xtest is None:
            raise RuntimeError("X11 dictation requires a display with XTEST")
        wanted = None
        if combo is not None:
            wanted = {p.strip().lower() for p in str(combo).split("+") if p.strip()}
        entry = {"combo": wanted, "callback": callback, "kind": kind}
        self._ensure_reader()
        self._hotkeys.append(entry)
        return entry

    _EVDEV_NAMES = {
        "KEY_LEFTCTRL": "ctrl", "KEY_RIGHTCTRL": "ctrl",
        "KEY_LEFTSHIFT": "shift", "KEY_RIGHTSHIFT": "shift",
        "KEY_LEFTALT": "alt", "KEY_RIGHTALT": "alt",
        "KEY_LEFTMETA": "windows", "KEY_RIGHTMETA": "windows",
        "KEY_SPACE": "space", "KEY_ESC": "esc",
    }

    @classmethod
    def _plain_name(cls, raw: str) -> str:
        return cls._EVDEV_NAMES.get(raw, raw.replace("KEY_", "").lower())

    def _ensure_reader(self):
        if self._input_monitor is not None:
            if self._input_monitor.error:
                raise RuntimeError("Linux keyboard observation failed: " + self._input_monitor.error)
            return
        from flow_linux_input import X11InputMonitor
        try:
            self._input_monitor = X11InputMonitor(self._fire)
            import atexit
            atexit.register(self._input_monitor.close)
            return
        except Exception as exc:
            self.missing.append("XInput2 keyboard observation: " + str(exc))
        if self._evdev_threads:
            return
        evdev = self._require_evdev()
        if evdev is None:
            raise RuntimeError("Linux keyboard observation requires XInput2 or readable evdev devices")
        try:
            devices = [evdev.InputDevice(path) for path in evdev.list_devices()]
        except OSError as exc:
            self.missing.append(
                "cannot read the keyboard devices (%s): add the user to the "
                "`input` group" % exc
            )
            raise RuntimeError("Cannot read Linux keyboard devices") from exc
        keyboards = [d for d in devices
                     if evdev.ecodes.EV_KEY in d.capabilities()]
        if not keyboards:
            self.missing.append("no readable keyboard device")
            raise RuntimeError("No readable Linux keyboard device; input access is required")
        for device in keyboards:
            thread = threading.Thread(
                target=self._read_device, args=(device, evdev), daemon=True
            )
            thread.start()
            self._evdev_threads.append(thread)

    def keyboard_error(self):
        if self._input_monitor is not None:
            return self._input_monitor.error
        if self._evdev_threads and not all(t.is_alive() for t in self._evdev_threads):
            return "A Linux keyboard disconnected; restart Flow State to reconnect safely"
        return None

    def _read_device(self, device, evdev):
        held = set()
        try:
            for event in device.read_loop():
                if event.type != evdev.ecodes.EV_KEY:
                    continue
                raw = evdev.categorize(event).keycode
                if not isinstance(raw, str):
                    raw = raw[0]
                name = self._plain_name(raw)
                if event.value == 1:
                    held.add(name)
                elif event.value == 0:
                    held.discard(name)
                self._fire(name, held, event.value)
        except OSError:
            pass

    def _defer_hotkey(self, combo, callback):
        # Ctrl+Win can be a tap, a hold, or the start of a longer shortcut.
        # Wait within the audio pre-roll. A quick release commits the tap.
        pressed_at = time.time()

        def fire():
            with self._hotkey_lock:
                if self._pending_hotkey is not pending:
                    return
                self._held_prefix = combo
                self.hotkey_pressed_at = pressed_at
                try:
                    callback()
                except Exception:
                    pass  # Keep the reader alive just like other key callbacks.
                finally:
                    self.hotkey_pressed_at = None
                    self._pending_hotkey = None

        timer = threading.Timer(HOLD_THRESHOLD, fire)
        timer.daemon = True
        pending = (combo, timer, fire, pressed_at)
        self._pending_hotkey = pending
        timer.start()

    def _fire(self, name, held, value):
        # Decide from the input time, before a tap callback can spend time starting up.
        now = time.time()
        pending = getattr(self, "_pending_hotkey", None)
        if pending and value in (0, 1):
            combo, timer, fire, pressed_at = pending
            timer.cancel()
            if (value == 0 and name in combo) or now - pressed_at >= HOLD_THRESHOLD:
                fire()
            else:
                with self._hotkey_lock:
                    if self._pending_hotkey is pending:
                        self._pending_hotkey = None
        prefix = getattr(self, "_held_prefix", None)
        if prefix and value == 0 and name in prefix:
            self._held_prefix = None
        for entry in list(self._hotkeys):
            kind, combo = entry["kind"], entry["combo"]
            callback = entry["callback"]
            try:
                if kind == "hook":
                    callback(KeyEvent(name, value))
                elif kind == "press" and value == 1 and name in combo:
                    callback(KeyEvent(name, value))
                elif kind == "release" and value == 0 and name in combo:
                    callback(KeyEvent(name, value, released_at=now))
                elif (kind == "hotkey" and value == 1
                      and name in combo and combo == held
                      and not (prefix and prefix < combo)):
                    if any(other["kind"] == "hotkey" and combo < other["combo"]
                           for other in self._hotkeys):
                        self._defer_hotkey(combo, callback)
                    else:
                        callback()
            except Exception:
                pass

    # ---- autostart

    @staticmethod
    def _autostart_file(app_name: str) -> str:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
        return os.path.join(base, "autostart", "%s.desktop" % app_name.lower())

    def get_autostart(self, app_name: str) -> bool:
        return os.path.exists(self._autostart_file(app_name))

    def set_autostart(self, app_name: str, on: bool, command: str) -> None:
        path = self._autostart_file(app_name)
        if not on:
            try:
                os.remove(path)
            except OSError:
                pass
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=%s\n"
                "Exec=%s\n"
                "Terminal=false\n"
                "X-GNOME-Autostart-enabled=true\n" % (app_name, command)
            )

    # ---- sound cues

    def play_cue(self, path: str) -> None:
        self.play_wav(path)

    def play_wav(self, path: str) -> None:
        """Fire and forget, exactly like the async play on Windows.

        A blocking play here would stall the key handler, which is the same
        mistake the handoff warns about with the Windows system beep.
        """
        if not self._player:
            return
        import subprocess

        player, args = self._player
        try:
            process = subprocess.Popen(
                [player] + args + [path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            # Reap the short-lived player without delaying the key handler.
            threading.Thread(target=process.wait, daemon=True,
                             name="flow-audio-reaper").start()
        except OSError:
            pass

    # ---- overlay chrome

    def make_overlay_passive(self, root) -> None:
        """Never take focus, and sit above everything.

        Tk's own override-redirect already hides the pill from the window
        manager, which is most of it. The rest is telling anything that looks
        that this window does not want input: the input hint off, and the dock
        type so a compositor treats it as furniture rather than an application
        window.
        """
        if getattr(root, "native_alpha", False):
            root._passive()
            return
        if self._display is None:
            return
        try:
            window = self._window(root.winfo_id())
            if window is None:
                return
            # An override-redirect window has no WM_HINTS at all, so editing
            # the hints it already has quietly does nothing. The property has
            # to be created. Caught on a real X server, where the hint read
            # back as absent while the code had "succeeded".
            from Xlib import Xutil

            hints = window.get_wm_hints()
            if hints is None:
                window.set_wm_hints(flags=Xutil.InputHint, input=0)
            else:
                hints.flags = int(hints.flags) | Xutil.InputHint
                hints.input = 0
                window.set_wm_hints(hints)
            kind = self._atom.get("_NET_WM_WINDOW_TYPE")
            dock = self._atom.get("_NET_WM_WINDOW_TYPE_DOCK")
            atom_type = self._atom.get("ATOM")
            if kind and dock and atom_type:
                window.change_property(kind, atom_type, 32, [dock])
            self._display.sync()
        except Exception:
            pass


class KeyEvent:
    """Key transition and optional release time before callback work."""

    __slots__ = ("name", "event_type", "released_at")

    def __init__(self, name, value, released_at=None):
        self.name = name
        self.event_type = "down" if value else "up"
        self.released_at = released_at


def detect(platform_name: str | None = None) -> Platform:
    """Pick the implementation for this machine."""
    name = platform_name if platform_name is not None else sys.platform
    if name.startswith("win"):
        return WindowsPlatform()
    if name.startswith("linux"):
        return LinuxX11Platform()
    return Platform()


PLATFORM = detect()
