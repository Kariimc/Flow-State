"""XInput2 observation, without grabbing keys or opening kernel devices."""
import select
import threading


class X11InputMonitor:
    def __init__(self, callback, *, include_test_devices=False):
        from Xlib import XK, display
        from Xlib.ext import xinput
        from Xlib.protocol import rq

        self.connection = display.Display()
        self.stop_event = threading.Event()
        self.callback = callback
        self.error = None
        self.xinput = xinput
        self.XK = XK
        self.held_codes = set()
        self.names = {}
        self.include_test_devices = include_test_devices
        self.synthetic_devices = set()
        try:
            version = self.connection.xinput_query_version()
            if version.major_version < 2:
                raise RuntimeError("XInput2 is required for Linux keyboard observation")
            # python-xlib exposes selection but does not decode RawKey events.
            # The fixed XI2 wire header ends before the optional valuator arrays.
            raw = rq.Struct(rq.Card16("deviceid"), rq.Card32("time"),
                            rq.Card32("detail"), rq.Card16("sourceid"),
                            rq.Card16("valuators_len"), rq.Card32("flags"), rq.Pad(4))
            opcode = self.connection.display.get_extension_major(xinput.extname)
            for kind in (xinput.RawKeyPress, xinput.RawKeyRelease):
                self.connection.ge_add_event_data(opcode, kind, raw)
            self.connection.screen().root.xinput_select_events([
                (xinput.AllMasterDevices, xinput.RawKeyPressMask | xinput.RawKeyReleaseMask),
                (xinput.AllDevices, xinput.HierarchyChangedMask),
            ])
            self.connection.sync()
            self.synthetic_devices = {
                device.deviceid for device in self.connection.xinput_query_device(xinput.AllDevices).devices
                if "XTEST" in device.name.upper()
            }
            for name, keysym in {
                "ctrl": ("Control_L", "Control_R"), "shift": ("Shift_L", "Shift_R"),
                "alt": ("Alt_L", "Alt_R"), "windows": ("Super_L", "Super_R"),
                "esc": ("Escape",), "space": ("space",), "enter": ("Return",),
                "tab": ("Tab",), "backspace": ("BackSpace",), "delete": ("Delete",),
                "caps lock": ("Caps_Lock",), "home": ("Home",), "end": ("End",),
                "left": ("Left",), "right": ("Right",), "up": ("Up",), "down": ("Down",),
                "page up": ("Prior",), "page down": ("Next",), "insert": ("Insert",),
            }.items():
                for symbol in keysym:
                    self.names[XK.string_to_keysym(symbol)] = name
            for number in range(1, 36):
                self.names[XK.string_to_keysym("F%d" % number)] = "f%d" % number
            self.thread = threading.Thread(target=self._run, daemon=True,
                                           name="flow-xinput2")
            self.thread.start()
        except Exception:
            self.connection.close()
            raise

    def _name(self, keycode):
        symbol = self.connection.keycode_to_keysym(keycode, 0)
        return self.names.get(symbol) or (self.XK.keysym_to_string(symbol) or str(symbol)).lower()

    def _run(self):
        try:
            while not self.stop_event.is_set():
                if not self.connection.pending_events():
                    if not select.select([self.connection], [], [], 0.2)[0]:
                        continue
                event = self.connection.next_event()
                kind = getattr(event, "evtype", None)
                if kind == self.xinput.HierarchyChanged:
                    devices = self.connection.xinput_query_device(self.xinput.AllDevices).devices
                    live = {device.deviceid for device in devices}
                    self.synthetic_devices = {device.deviceid for device in devices
                                              if "XTEST" in device.name.upper()}
                    if any(source not in live for source, _ in self.held_codes):
                        raise RuntimeError("A held keyboard disconnected; restart to reconnect safely")
                    continue
                if kind not in (self.xinput.RawKeyPress, self.xinput.RawKeyRelease):
                    continue
                if not self.include_test_devices and event.data.sourceid in self.synthetic_devices:
                    continue
                code = int(event.data.detail)
                identity = (int(event.data.sourceid), code)
                value = 1 if kind == self.xinput.RawKeyPress else 0
                if value and identity in self.held_codes:
                    continue
                if value:
                    self.held_codes.add(identity)
                else:
                    self.held_codes.discard(identity)
                held = {self._name(c) for _, c in self.held_codes}
                self.callback(self._name(code), held, value)
        except Exception as exc:
            if not self.stop_event.is_set():
                self.error = str(exc)
        finally:
            self.connection.close()

    def close(self):
        self.stop_event.set()
        if threading.current_thread() is not self.thread:
            self.thread.join(timeout=1)
