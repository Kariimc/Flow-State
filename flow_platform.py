"""Flow State - the platform layer.

Every call only one operating system can answer lives behind ``Platform``.
``flow.py`` and ``flow_hub.py`` talk to this interface and never to ``ctypes``,
``winreg``, ``winsound`` or the raw input backend, so bringing up a second
operating system is a new subclass here rather than an edit spread across
thirty call sites.

Windows is the only implementation today. Its code was moved here unchanged:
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

import keyboard


EMPTY_WINDOW = {"hwnd": 0, "process": "", "title": ""}


class Platform:
    """What Flow State needs from an operating system."""

    name = "unknown"

    # ---- windows and their identity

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

    def send_keys(self, combo: str) -> None:
        keyboard.send(combo)

    def write_keys(self, text: str, delay: float) -> None:
        keyboard.write(text, delay=delay)

    def is_pressed(self, key: str) -> bool:
        return keyboard.is_pressed(key)

    def add_hotkey(self, combo: str, callback):
        return keyboard.add_hotkey(combo, callback)

    def on_press_key(self, key: str, callback, suppress: bool = False):
        return keyboard.on_press_key(key, callback, suppress=suppress)

    def on_release_key(self, key: str, callback, suppress: bool = False):
        return keyboard.on_release_key(key, callback, suppress=suppress)

    def hook_keyboard(self, callback):
        return keyboard.hook(callback)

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


def detect(platform_name: str | None = None) -> Platform:
    """Pick the implementation for this machine."""
    name = platform_name if platform_name is not None else sys.platform
    if name.startswith("win"):
        return WindowsPlatform()
    return Platform()


PLATFORM = detect()
