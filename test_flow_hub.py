import queue
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from tkinter import font as tkfont
from types import SimpleNamespace
from unittest import mock

import flow
import flow_hub
import flow_pill
from flow_hub import Hub, PillPreview
from test_quiet import demand_screen


def cancel_tk_callbacks(root, owner):
    for callback_id in root.tk.call("after", "info"):
        try:
            owner.after_cancel(callback_id)
        except tk.TclError:
            pass

class FakeHistory:
    def __init__(self):
        self.records = []

    def read(self):
        return list(self.records)

    def save_correction(self, record_id, corrected):
        record = next((item for item in self.records if item["id"] == record_id), None)
        if record is None:
            return None
        record["corrected"] = corrected
        record["corrected_at"] = "2026-07-14T12:00:00"
        return dict(record)

    def stats(self, *_args):
        return {
            "dictations": 0,
            "words": 0,
            "minutes": 0.0,
            "average_latency": 0.0,
            "median_delivery_latency": 0.0,
            "p95_delivery_latency": 0.0,
            "timed_deliveries": 0,
            "cutoff_warnings": 0,
            "recovered_sessions": 0,
            "top_profile": "default",
        }

    def prune(self, _days):
        return 0

    def clear(self):
        return 0

    def delete(self, _record_id):
        return False


class FakeCorrections:
    def __init__(self):
        self.records = []

    def read(self, status=None):
        records = list(self.records)
        return [item for item in records if item["status"] == status] if status else records

    def stats(self):
        return {
            "pending": sum(item["status"] == "pending" for item in self.records),
            "approved": sum(item["status"] == "approved" for item in self.records),
            "rejected": sum(item["status"] == "rejected" for item in self.records),
        }

    def observe(self, spoken, replacement, **_kwargs):
        item = {
            "id": f"pair-{len(self.records) + 1}",
            "spoken": spoken,
            "replacement": replacement,
            "status": "pending",
            "matches": 1,
        }
        self.records.append(item)
        return item

    def clear(self):
        count = len(self.records)
        self.records = []
        return count
    def set_status(self, correction_id, status):
        item = next((item for item in self.records if item["id"] == correction_id), None)
        if item is None:
            return False
        item["status"] = status
        return True

class FakeRecovery:
    def __init__(self):
        self.records = [{
            "id": "20260712-094200-abcdef12",
            "started": "2026-07-12T09:42:00",
            "profile": "notes",
            "source": "dictation",
            "text": "Recovered launch notes",
            "segments": 2,
        }]
        self.completed = []

    def orphans(self):
        return list(self.records)

    def complete(self, session_id):
        if session_id not in {record["id"] for record in self.records}:
            return False
        self.completed.append(session_id)
        self.records = [record for record in self.records if record["id"] != session_id]
        return True


class FakeDelivery:
    def __init__(self):
        self.records = [{
            "id": "20260712-095000-fedcba98",
            "timestamp": "2026-07-12T09:50:00",
            "text": "Protected queued text",
            "target": {"hwnd": 42, "process": "notepad.exe", "title": "Notes"},
            "profile": "notes",
            "source": "dictation",
            "reason": "OSError: blocked",
        }]
        self.completed = []

    def read(self):
        return list(self.records)

    def complete(self, record_id):
        if record_id not in {record["id"] for record in self.records}:
            return False
        self.completed.append(record_id)
        self.records = [record for record in self.records if record["id"] != record_id]
        return True


class ImmediateThread:
    def __init__(self, *, target, daemon):
        self.target = target

    def start(self):
        self.target()


def buttons(widget):
    found = []
    for child in widget.winfo_children():
        if isinstance(child, tk.Button):
            found.append(child)
        found.extend(buttons(child))
    return found


OFFSCREEN = "+-4000+-4000"     # far outside any real monitor


def _quiet_hub(root, app):
    """A real Hub, built where nobody can see it.

    `Hub` opens a Toplevel, and the tests only ever withdrew the *root*, so
    every one of these tests threw a settings window over whatever Kariim was
    doing. Parked rather than withdrawn, because the layout assertions below
    need the window laid out for real."""
    hub = Hub(root, app)
    hub.top.geometry(OFFSCREEN)
    hub.top.update_idletasks()
    return hub


class HubControlTests(unittest.TestCase):
    PAGE_BUTTONS = {
        "history": {"Copy", "Play", "Retry", "Reprocess", "Save correction", "Delete"},
        "recovery": {"Copy text", "Retry delivery", "Remove..."},
        "delivery": {"Copy text", "Retry delivery", "Remove..."},
        "dictionary": {"Add word", "Add", "Delete"},
        "accuracy": {"Review history"},
        "general": set(),
        "dictation": set(),
        "audio": {"Test microphone"},
        "appearance": set(),
        "privacy": {"Clear history...", "Clear learned corrections..."},
        "files": {"Choose WAV..."},
        "stats": set(),
    }

    def setUp(self):
        demand_screen()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = tk.Tk()
        self.root.withdraw()
        self.patches = [
            mock.patch.object(flow, "BASE_DIR", self.temp.name),
            mock.patch.object(flow, "DICT", SimpleNamespace(path=str(Path(self.temp.name) / "dictionary.txt"))),
            mock.patch.object(flow, "HISTORY", FakeHistory()),
            mock.patch.object(flow, "CORRECTIONS", FakeCorrections()),
            mock.patch.object(flow, "RECOVERY", FakeRecovery()),
            mock.patch.object(flow, "DELIVERY", FakeDelivery()),
            mock.patch.object(flow, "get_autostart", return_value=False),
            mock.patch.object(flow, "available_microphones", return_value=[]),
            mock.patch.object(flow, "save_settings"),
            mock.patch.object(flow, "set_autostart"),
            mock.patch.object(flow, "find_delivery_target", return_value=42),
            mock.patch.object(Hub, "test_microphone"),
            mock.patch.object(Hub, "clear_history"),
            mock.patch.object(Hub, "clear_corrections"),
            mock.patch.object(Hub, "choose_wav"),
            mock.patch.object(Hub, "copy_recovery"),
            mock.patch.object(Hub, "retry_recovery"),
            mock.patch.object(Hub, "delete_recovery"),
            mock.patch.object(Hub, "copy_delivery"),
            mock.patch.object(Hub, "retry_delivery"),
            mock.patch.object(Hub, "delete_delivery"),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.root.destroy)
        self.hub = _quiet_hub(self.root, flow)
        self.addCleanup(cancel_tk_callbacks, self.root, self.hub.top)
        self.root.update_idletasks()


    def test_every_page_renders_and_every_command_button_invokes(self):
        for page, expected in self.PAGE_BUTTONS.items():
            with self.subTest(page=page):
                self.hub.show_page(page)
                self.root.update_idletasks()
                visible = {
                    button.cget("text"): button
                    for button in buttons(self.hub.page)
                }
                self.assertEqual(set(visible), expected)
                for button in visible.values():
                    button.invoke()

        footer = {button.cget("text"): button for button in buttons(self.hub.footer)}
        self.assertEqual(set(footer), {"Save changes", "Reset page"})
        footer["Save changes"].invoke()
        flow.save_settings.assert_called_once()
        saved = flow.save_settings.call_args.args[0]
        self.assertEqual(saved["UNDO_HOTKEY"], flow.UNDO_HOTKEY)
        self.assertEqual(saved["REDO_HOTKEY"], flow.REDO_HOTKEY)
        self.assertEqual(saved["CORRECTION_MODE"], "always_review")
        flow.set_autostart.assert_called_once()
        footer["Reset page"].invoke()

    def test_no_sidebar_label_is_given_less_room_than_its_own_text(self):
        """The sidebar is a hard width and the fonts are not, so this asserts
        the fit in whatever fonts the machine actually resolved. It is the
        check that was missing when the wordmark clipped on Windows and fitted
        everywhere the substitute fonts were narrower.

        It measures allotted width against text width rather than a frame's
        requested width against `SIDEBAR_W`: a row that asks for too much is
        not squeezed evenly, so the visible casualty was the delivery badge,
        cut to 13px of the 20 its count needed, while the frame around it
        still looked plausible.

        Every page is selected in turn because the selected row is the wide
        one - `show_page` swaps its label to Semibold - and every badge is
        given a two-digit count, because a row that holds "1" today has to
        hold "12" the first time the queue backs up."""
        self.root.update_idletasks()
        self.hub._update_delivery_badge(99)
        self.hub._update_recovery_badge(99)
        self.hub._update_accuracy_badge(99)
        for key, _label in flow_hub.Hub.NAV:
            self.hub.show_page(key)
            self.hub.top.update_idletasks()
            for label in self._sidebar_labels(self.hub.sidebar):
                text = label.cget("text")
                if not text:
                    continue
                metrics = tkfont.Font(root=self.root, font=label.cget("font"))
                asked = str(label.cget("font")).strip("{}").rsplit(" ", 1)[0]
                if metrics.actual("family").lower() != asked.strip("{}").lower():
                    continue          # substituted face: not the product's metrics
                needs = metrics.measure(text) + 2 * int(str(label.cget("padx")))
                with self.subTest(page=key, text=text):
                    self.assertGreaterEqual(
                        label.winfo_width(), needs,
                        "on %s, %r needs %dpx and was given %dpx"
                        % (key, text, needs, label.winfo_width()),
                    )

    def test_the_sidebar_grows_rather_than_shaving_anything_inside_it(self):
        """`SIDEBAR_W` is a floor, and the fonts decide the rest.

        170 was tuned against substituted fonts. On Windows, where Segoe UI
        and Georgia are real and wider, it did not hold the content - and the
        two ways it failed were both silent: the badge was shrunk below its
        floor and dropped entirely, and "Delivery queue" was cut to "Delivery
        qu" with its count sliced in half. So this pins the trade. Squeeze the
        floor to nothing and the sidebar must widen instead: the badge is
        still there at full size, and the type is still at the size it was
        tuned to."""
        def build(floor):
            with mock.patch.object(flow_hub, "SIDEBAR_W", floor):
                hub = _quiet_hub(self.root, flow)
                self.addCleanup(cancel_tk_callbacks, self.root, hub.top)
                self.root.update_idletasks()
                sized = {
                    label.cget("text"): tkfont.Font(
                        root=self.root, font=label.cget("font")).cget("size")
                    for label in self._sidebar_labels(hub.sidebar)
                    if label.cget("text")}
                measured = (hub.sidebar_w,
                            hub._brand_mark.width() if hub._brand_mark else 0,
                            sized)
                hub.top.destroy()
                return measured

        wide, mark, type_at = build(flow_hub.SIDEBAR_W)
        # device pixels, not logical: see Hub._pixel_scale
        self.assertGreaterEqual(mark, flow_hub.BRAND_MARK)

        narrow_w, narrow_mark, narrow_type = build(1)
        self.assertLessEqual(narrow_w, wide,
                             "the floor made the sidebar narrower, not wider")
        self.assertEqual(narrow_mark, mark, "the badge shrank to fit a floor")
        self.assertEqual(narrow_type, type_at, "the type shrank to fit a floor")

        roomy_w, roomy_mark, _t = build(wide + 90)
        self.assertEqual(roomy_w, wide + 90, "the floor stopped raising the width")
        self.assertEqual(roomy_mark, mark)

    def test_the_brand_appears_once_and_carries_the_pills_own_badge(self):
        """The F was drawn twice - once in Bodoni in the sidebar, once as a
        different piece of art beside the page title - and neither was the
        mark the pill wears. One brand, one drawing, cut from the pill's own
        art so they cannot drift."""
        self.root.update_idletasks()
        self.assertIsNotNone(self.hub._brand_mark, "the sidebar has no badge")
        header_images = [
            child for child in self._descendants(self.hub.header)
            if child.winfo_class() == "Label" and child.cget("image")]
        self.assertEqual(header_images, [],
                         "the page header is still drawing a second mark")
        badge = flow_pill.build_badge_image(
            flow_hub.BRAND_MARK, flow.THEME, flow.ASSETS_DIR,
            self.hub.colors["paper2"])
        self.assertIsNotNone(badge, "the badge does not render from the art")
        self.assertEqual(badge.size, (flow_hub.BRAND_MARK, flow_hub.BRAND_MARK))
        self.assertEqual(
            self.hub._brand_mark.width(),
            round(flow_hub.BRAND_MARK * self.hub._pixel_scale()),
            "the badge was not rendered at the display's real density")

    def test_the_badge_renders_in_both_themes(self):
        """The mark is cut from theme-specific art, so "it works" has to mean
        both. The dark art is a separate file and a separate keying - a light
        badge on the night paper would be a white tile."""
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                with mock.patch.object(flow, "THEME", theme):
                    hub = _quiet_hub(self.root, flow)
                    self.addCleanup(cancel_tk_callbacks, self.root, hub.top)
                    self.root.update_idletasks()
                    self.assertIsNotNone(hub._brand_mark)
                    self.assertEqual(
                        hub._brand_mark.width(),
                        round(flow_hub.BRAND_MARK * hub._pixel_scale()))
                    badge = flow_pill.build_badge_image(
                        flow_hub.BRAND_MARK, theme, flow.ASSETS_DIR,
                        hub.colors["paper2"])
                    hub.top.destroy()
                self.assertIsNotNone(badge, "no badge for the %s art" % theme)
                # it has to actually be the badge, not a flat tile of paper
                colours = badge.convert("RGB").getcolors(maxcolors=1 << 16)
                self.assertGreater(len(colours), 200,
                                   "the %s badge came out flat" % theme)

    @classmethod
    def _descendants(cls, widget, found=None):
        found = [] if found is None else found
        for child in widget.winfo_children():
            found.append(child)
            cls._descendants(child, found)
        return found

    @classmethod
    def _sidebar_labels(cls, widget, found=None):
        found = [] if found is None else found
        if widget.winfo_class() == "Label":
            found.append(widget)
        for child in widget.winfo_children():
            cls._sidebar_labels(child, found)
        return found

    def test_appearance_uses_the_real_icon_family(self):
        # A fresh checkout has the source art, not the ignored generated ICOs.
        with mock.patch.object(flow, "ICON_FILE", str(Path(self.temp.name) / "flow.ico")), mock.patch.object(
            flow, "TRAY_ICON_FILE", str(Path(self.temp.name) / "tray.ico")
        ):
            self.assertTrue(flow.build_brand_icons())
            self._check_icon_family()

    def _check_icon_family(self):
        self.hub.show_page("appearance")
        self.root.update_idletasks()
        labels = []
        pending = [self.hub.page]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.Label):
                labels.append(widget.cget("text"))
        self.assertIn("Desktop + Hub", labels)
        self.assertIn("Tray", labels)
        self.assertEqual(len(self.hub._appearance_images), 2)

    def test_appearance_offers_every_waveform_style_and_previews_the_real_pill(self):
        self.hub.show_page("appearance")
        self.root.update_idletasks()
        menus = []
        previews = []
        pending = [self.hub.page]
        while pending:
            widget = pending.pop()
            pending.extend(widget.winfo_children())
            if isinstance(widget, tk.OptionMenu):
                menu = widget["menu"]
                menus.append([
                    menu.entrycget(i, "label")
                    for i in range(menu.index("end") + 1)
                ])
            if isinstance(widget, PillPreview):
                previews.append(widget)

        self.assertIn(list(flow_pill.STYLE_LABELS), menus)
        self.assertEqual(len(previews), 1)
        # the preview is the shipped art, not a redraw of it
        self.assertIsNotNone(previews[0].photo)
        self.assertIsNotNone(previews[0].wave)

    def test_saving_appearance_persists_the_style_and_reaches_the_live_pill(self):
        self.hub.show_page("appearance")
        self.root.update_idletasks()
        self.hub.wave_style_var.set(flow_pill.KEY_TO_LABEL["ribbon"])
        events = queue.Queue()
        with mock.patch.object(flow, "ui_events", events):
            self.hub.save_settings()

        saved = flow.save_settings.call_args.args[0]
        self.assertEqual(saved["WAVE_STYLE"], "ribbon")
        self.assertEqual(
            events.get_nowait(),
            ("appearance", {"wave_style": "ribbon", "theme": saved["THEME"],
                            "pill_size": saved["PILL_SIZE"]}),
        )

    def test_a_settings_file_naming_an_unknown_style_still_shows_a_waveform(self):
        with mock.patch.object(flow, "WAVE_STYLE", "spectrogram"):
            hub = _quiet_hub(self.root, flow)
            self.addCleanup(cancel_tk_callbacks, self.root, hub.top)
            self.addCleanup(hub.top.destroy)
        self.assertEqual(
            hub.wave_style_var.get(),
            flow_pill.KEY_TO_LABEL[flow_pill.DEFAULT_STYLE],
        )

    def test_history_correction_creates_reviewable_pair_without_overwriting_final(self):
        flow.HISTORY.records = [{
            "id": "record-1",
            "timestamp": "2026-07-14T12:00:00",
            "original": "floor state is ready",
            "final": "Floor state is ready.",
            "audio_path": "",
        }]
        self.hub.show_page("history")
        self.hub.history_list.selection_set(0)
        self.hub.select_history()
        self.hub.history_correction.delete("1.0", "end")
        self.hub.history_correction.insert("1.0", "Flow State is ready.")
        self.hub.save_history_correction()

        saved = flow.HISTORY.records[0]
        self.assertEqual(saved["final"], "Floor state is ready.")
        self.assertEqual(saved["corrected"], "Flow State is ready.")
        self.assertEqual(flow.CORRECTIONS.records[0]["spoken"], "Floor state")
        self.assertEqual(flow.CORRECTIONS.records[0]["replacement"], "Flow State")
        self.assertEqual(flow.CORRECTIONS.records[0]["status"], "pending")

    def test_repeat_mode_keeps_first_observation_hidden_and_pending(self):
        flow.CORRECTIONS.records = [{
            "id": "pair-1",
            "spoken": "pair a key",
            "replacement": "Parakeet",
            "status": "pending",
            "matches": 1,
        }]
        self.hub.correction_mode_var.set("Review after 2 matches")
        self.hub.show_page("accuracy")
        self.root.update_idletasks()
        labels = {button.cget("text") for button in buttons(self.hub.page)}
        self.assertNotIn("Approve", labels)
        self.assertEqual(flow.CORRECTIONS.records[0]["status"], "pending")
    def test_accuracy_page_approves_pending_pair(self):
        flow.CORRECTIONS.records = [{
            "id": "pair-1",
            "spoken": "pair a key",
            "replacement": "Parakeet",
            "status": "pending",
            "matches": 2,
        }]
        self.hub.show_page("accuracy")
        self.root.update_idletasks()
        approve = next(
            button for button in buttons(self.hub.page)
            if button.cget("text") == "Approve"
        )
        approve.invoke()
        self.assertEqual(flow.CORRECTIONS.records[0]["status"], "approved")
    def test_history_actions_fit_supported_window_widths(self):
        for geometry in ("800x560", "940x680"):
            with self.subTest(geometry=geometry):
                self.hub.top.geometry(geometry)
                self.hub.show_page("history")
                self.hub.top.update()
                left = self.hub.top.winfo_rootx()
                right = left + self.hub.top.winfo_width()
                action_buttons = [
                    button for button in buttons(self.hub.page)
                    if button.cget("text") in self.PAGE_BUTTONS["history"]
                ]
                self.assertEqual(len(action_buttons), 6)
                for button in action_buttons:
                    self.assertGreaterEqual(button.winfo_rootx(), left)
                    self.assertLessEqual(
                        button.winfo_rootx() + button.winfo_width(), right
                    )

    @unittest.skipUnless(sys.platform == "win32", "native Windows Edit control")
    def test_native_standard_edit_snapshot_and_password_exclusion(self):
        ctypes = flow.PLATFORM.ctypes
        wintypes = flow.PLATFORM.wintypes
        user32 = ctypes.windll.user32
        create = user32.CreateWindowExW
        create.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        ]
        create.restype = wintypes.HWND
        self.hub.top.deiconify()
        self.hub.top.lift()
        self.hub.top.update()
        parent = self.hub.top.winfo_id()
        base_style = 0x40000000 | 0x10000000 | 0x00010000 | 0x00800000

        def make_edit(style):
            control = int(create(
                0, "EDIT", "abc", base_style | style,
                20, 20, 180, 28, parent, 0, 0, None,
            ) or 0)
            self.assertTrue(control)
            user32.SetForegroundWindow(parent)
            user32.SetFocus(control)
            flow._send_message_timeout(control, 0x00B1, 3, 3)
            self.hub.top.update()
            return control

        edit = make_edit(0x0080)
        try:
            snapshot = flow._edit_snapshot(parent, edit)
            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot["text"], "abc")
            self.assertEqual(snapshot["selection_end"], 3)
        finally:
            user32.DestroyWindow(edit)

        password = make_edit(0x0020)
        try:
            self.assertIsNone(flow._edit_snapshot(parent, password))
        finally:
            user32.DestroyWindow(password)
    def test_reprocess_lab_copy_and_back_buttons_invoke(self):
        record = {
            "id": "saved-audio",
            "final": "Launch notes",
            "original": "raw launch notes",
            "audio_path": str(Path(self.temp.name) / "saved.wav"),
        }
        previews = {
            "Verbatim": "raw launch notes",
            "Light": "Launch notes.",
            "Notes": "- Launch notes",
            "Email": "Hi team,\n\nLaunch notes.",
            "Coding": "Launch scope: launch notes",
        }
        with (
            mock.patch.object(flow, "reprocess_previews", return_value=previews),
            mock.patch("flow_hub.pyperclip.copy") as copy,
        ):
            self.hub.show_reprocess_lab(record)
            self.root.update_idletasks()
            lab_buttons = buttons(self.hub.page)
            self.assertEqual(
                [button.cget("text") for button in lab_buttons].count("Copy"), 5
            )
            for button in lab_buttons:
                if button.cget("text") == "Copy":
                    button.invoke()
            self.assertEqual(copy.call_count, 5)
            back = next(
                button for button in lab_buttons
                if button.cget("text") == "Back to history"
            )
            back.invoke()
            self.assertEqual(self.hub.title.cget("text"), "History")

    def test_stats_labels_completed_recoveries(self):
        self.hub.show_page("stats")
        self.root.update_idletasks()

        def label_texts(widget):
            found = []
            for child in widget.winfo_children():
                if isinstance(child, tk.Label):
                    found.append(child.cget("text"))
                found.extend(label_texts(child))
            return found

        labels = label_texts(self.hub.page)
        self.assertIn("Recovered sessions", labels)
        self.assertNotIn("Recoverable sessions", labels)


class RecoveryInboxBehaviorTests(unittest.TestCase):
    def setUp(self):
        demand_screen()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = tk.Tk()
        self.root.withdraw()
        self.recovery = FakeRecovery()
        self.patches = [
            mock.patch.object(flow, "BASE_DIR", self.temp.name),
            mock.patch.object(
                flow, "DICT",
                SimpleNamespace(path=str(Path(self.temp.name) / "dictionary.txt")),
            ),
            mock.patch.object(flow, "HISTORY", FakeHistory()),
            mock.patch.object(flow, "CORRECTIONS", FakeCorrections()),
            mock.patch.object(flow, "RECOVERY", self.recovery),
            mock.patch.object(flow, "get_autostart", return_value=False),
            mock.patch.object(flow, "available_microphones", return_value=[]),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.root.destroy)
        self.hub = _quiet_hub(self.root, flow)
        self.addCleanup(cancel_tk_callbacks, self.root, self.hub.top)
        self.hub.show_page("recovery")
        self.root.update_idletasks()


    def test_copy_uses_selected_recovered_text(self):
        with mock.patch("flow_hub.pyperclip.copy") as copy:
            self.hub.copy_recovery()
        copy.assert_called_once_with("Recovered launch notes")

    def test_confirmed_remove_uses_guarded_recovery_delete(self):
        with mock.patch("flow_hub.messagebox.askyesno", return_value=True):
            self.hub.delete_recovery()
        self.assertEqual(
            self.recovery.completed,
            ["20260712-094200-abcdef12"],
        )
        self.assertEqual(self.recovery.records, [])

    def test_successful_retry_delivers_then_removes_recovery_copy(self):
        with (
            mock.patch("flow_hub.messagebox.askyesno", return_value=True),
            mock.patch("flow_hub.threading.Thread", ImmediateThread),
            mock.patch.object(self.hub.top, "after", side_effect=lambda _delay, callback: callback()),
            mock.patch.object(self.hub, "show"),
            mock.patch.object(self.hub, "flash"),
            mock.patch.object(flow, "deliver_text", return_value={"id": "history"}) as deliver,
        ):
            self.hub.retry_recovery()
        deliver.assert_called_once_with(
            "Recovered launch notes",
            trailing_space=False,
            original="Recovered launch notes",
            profile="notes",
            source="recovery",
        )
        self.assertEqual(
            self.recovery.completed,
            ["20260712-094200-abcdef12"],
        )

    def test_failed_retry_keeps_recovery_copy(self):
        with (
            mock.patch("flow_hub.messagebox.askyesno", return_value=True),
            mock.patch("flow_hub.threading.Thread", ImmediateThread),
            mock.patch.object(self.hub.top, "after", side_effect=lambda _delay, callback: callback()),
            mock.patch.object(self.hub, "show"),
            mock.patch.object(self.hub, "flash"),
            mock.patch.object(flow, "deliver_text", side_effect=RuntimeError("locked")),
        ):
            self.hub.retry_recovery()
        self.assertEqual(self.recovery.completed, [])
        self.assertEqual(len(self.recovery.records), 1)

    def test_audio_retry_retranscribes_instead_of_redelivering_old_text(self):
        audio_path = Path(self.temp.name) / "recovered.wav"
        audio_path.write_bytes(b"demo")
        self.recovery.records[0]["audio_path"] = str(audio_path)
        self.hub.show_page("recovery")
        self.root.update_idletasks()
        with (
            mock.patch.object(flow, "runtime_ready", True),
            mock.patch("flow_hub.messagebox.askyesno", return_value=True),
            mock.patch("flow_hub.threading.Thread", ImmediateThread),
            mock.patch.object(self.hub.top, "after", side_effect=lambda _delay, callback: callback()),
            mock.patch.object(self.hub, "show"),
            mock.patch.object(self.hub, "flash"),
            mock.patch.object(flow, "transcribe_wav_path", return_value={"id": "history"}) as transcribe,
            mock.patch.object(flow, "deliver_text") as deliver,
        ):
            self.hub.retry_recovery()
        transcribe.assert_called_once_with(str(audio_path), "recovery")
        deliver.assert_not_called()
        self.assertEqual(
            self.recovery.completed,
            ["20260712-094200-abcdef12"],
        )

    def test_retry_keeps_recovery_copy_when_history_save_fails(self):
        with (
            mock.patch("flow_hub.messagebox.askyesno", return_value=True),
            mock.patch("flow_hub.threading.Thread", ImmediateThread),
            mock.patch.object(self.hub.top, "after", side_effect=lambda _delay, callback: callback()),
            mock.patch.object(self.hub, "show"),
            mock.patch.object(self.hub, "flash"),
            mock.patch.object(flow, "deliver_text", return_value=None),
        ):
            self.hub.retry_recovery()
        self.assertEqual(self.recovery.completed, [])
        self.assertEqual(len(self.recovery.records), 1)


class DeliveryQueueBehaviorTests(unittest.TestCase):
    def setUp(self):
        demand_screen()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = tk.Tk()
        self.root.withdraw()
        self.delivery = FakeDelivery()
        self.patches = [
            mock.patch.object(flow, "BASE_DIR", self.temp.name),
            mock.patch.object(
                flow, "DICT",
                SimpleNamespace(path=str(Path(self.temp.name) / "dictionary.txt")),
            ),
            mock.patch.object(flow, "HISTORY", FakeHistory()),
            mock.patch.object(flow, "CORRECTIONS", FakeCorrections()),
            mock.patch.object(flow, "RECOVERY", FakeRecovery()),
            mock.patch.object(flow, "DELIVERY", self.delivery),
            mock.patch.object(flow, "get_autostart", return_value=False),
            mock.patch.object(flow, "available_microphones", return_value=[]),
            mock.patch.object(flow, "find_delivery_target", return_value=42),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.root.destroy)
        self.hub = _quiet_hub(self.root, flow)
        self.addCleanup(cancel_tk_callbacks, self.root, self.hub.top)
        self.hub.show_page("delivery")
        self.root.update_idletasks()


    def test_copy_uses_selected_queued_text(self):
        with mock.patch("flow_hub.pyperclip.copy") as copy:
            self.hub.copy_delivery()
        copy.assert_called_once_with("Protected queued text")

    def test_confirmed_remove_deletes_only_selected_queue_record(self):
        with mock.patch("flow_hub.messagebox.askyesno", return_value=True):
            self.hub.delete_delivery()
        self.assertEqual(self.delivery.completed, ["20260712-095000-fedcba98"])
        self.assertEqual(self.delivery.records, [])

    def test_successful_retry_removes_queue_record(self):
        record = self.delivery.records[0]
        with (
            mock.patch("flow_hub.messagebox.askyesno", return_value=True),
            mock.patch("flow_hub.threading.Thread", ImmediateThread),
            mock.patch.object(self.hub.top, "after", side_effect=lambda _delay, callback: callback()),
            mock.patch.object(self.hub, "show"),
            mock.patch.object(self.hub, "flash"),
            mock.patch.object(flow, "retry_queued_delivery", return_value=True) as retry,
        ):
            self.hub.retry_delivery()
        retry.assert_called_once_with(record)
        self.assertEqual(self.delivery.completed, ["20260712-095000-fedcba98"])

    def test_failed_retry_keeps_queue_record(self):
        with (
            mock.patch("flow_hub.messagebox.askyesno", return_value=True),
            mock.patch("flow_hub.threading.Thread", ImmediateThread),
            mock.patch.object(self.hub.top, "after", side_effect=lambda _delay, callback: callback()),
            mock.patch.object(self.hub, "show"),
            mock.patch.object(self.hub, "flash"),
            mock.patch.object(flow, "retry_queued_delivery", return_value=False),
        ):
            self.hub.retry_delivery()
        self.assertEqual(self.delivery.completed, [])
        self.assertEqual(len(self.delivery.records), 1)

    def test_closed_target_disables_retry(self):
        with mock.patch.object(flow, "find_delivery_target", return_value=0):
            self.hub.select_delivery()
        self.assertEqual(str(self.hub.delivery_retry_button.cget("state")), "disabled")


if __name__ == "__main__":
    unittest.main()
