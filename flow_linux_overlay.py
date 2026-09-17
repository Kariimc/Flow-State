"""Native RGBA Linux surface for the existing pill's drawing operations.

Tk still owns the Hub and timers. GTK owns only the passive overlay window;
the artwork, six waveforms, dimensions and state machine remain shared.
"""
import math
import re
import tkinter as tk

import cairo
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo


class LinuxOverlayRoot:
    native_alpha = True

    def __init__(self, master=None):
        self.controller = tk.Toplevel(master) if master is not None else tk.Tk()
        self.controller.withdraw()
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Flow State pill")
        self.window.set_decorated(False)
        self.window.set_accept_focus(False)
        self.window.set_focus_on_map(False)
        self.window.set_keep_above(True)
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)
        self.window.set_app_paintable(True)
        visual = self.window.get_screen().get_rgba_visual()
        if visual is None or not self.window.get_screen().is_composited():
            self.window.destroy()
            self.controller.destroy()
            raise RuntimeError("Linux overlay requires an active desktop compositor with RGBA support")
        self.window.set_visual(visual)
        self.window.connect("realize", self._passive)
        self.window.connect("map-event", self._passive)
        self.window.connect("delete-event", lambda *_: True)
        self.closed = False
        self.alpha = 1.0
        self.x = self.y = 0
        self.width, self.height = 150, 26
        self.flow_canvas = LinuxCanvas
        self._pump()

    def __getattr__(self, name):
        return getattr(self.controller, name)

    def _passive(self, *_):
        window = self.window.get_window()
        if window is not None:
            window.input_shape_combine_region(cairo.Region(), 0, 0)
        return False

    def _pump(self):
        if self.closed:
            return
        context = GLib.MainContext.default()
        for _ in range(64):
            if not context.pending():
                break
            context.iteration(False)
        self.controller.after(10, self._pump)

    def overrideredirect(self, _value):
        pass  # GTK decorations and focus are configured before realization.

    def configure(self, **_options):
        pass  # The native surface always clears to transparent.

    def attributes(self, name, value=None):
        if name == "-alpha":
            if value is not None:
                self.alpha = float(value)
                self.window.set_opacity(self.alpha)
            return self.alpha
        if name == "-transparentcolor":
            return "#ff00ff"
        if name == "-topmost":
            return True
        raise tk.TclError("Unsupported Linux overlay attribute: " + name)

    def geometry(self, value=None):
        if value is None:
            return f"{self.width}x{self.height}+{self.x}+{self.y}"
        match = re.fullmatch(r"(?:(\d+)x(\d+))?([+-]\d+)([+-]\d+)", value.replace("+-", "-"))
        if match is None:
            raise ValueError("Invalid overlay geometry")
        width, height, x, y = match.groups()
        if width is not None:
            self.width, self.height = int(width), int(height)
            self.window.resize(self.width, self.height)
        self.x, self.y = int(x), int(y)
        self.window.move(self.x, self.y)

    def winfo_x(self):
        return self.x

    def winfo_y(self):
        return self.y

    def deiconify(self):
        self.window.show_all()
        self._passive()

    def withdraw(self):
        self.window.hide()

    def destroy(self):
        if not self.closed:
            self.closed = True
            self.window.destroy()
            self.controller.destroy()


class LinuxCanvas:
    """Only the Canvas operations used by flow_pill and Overlay, drawn by Cairo."""

    def __init__(self, root, width, height, **_options):
        self.root = root
        self.items = {}
        self.serial = 0
        self.area = Gtk.DrawingArea()
        self.area.set_size_request(width, height)
        self.area.connect("draw", self.draw)
        root.window.add(self.area)

    def pack(self):
        pass

    def bind(self, *_args):
        pass  # The passive surface must never consume editor input.

    def configure(self, width, height):
        self.area.set_size_request(int(width), int(height))

    def _create(self, kind, coordinates, options):
        self.serial += 1
        if kind == "image":
            import io
            stream = io.BytesIO()
            options["image"].save(stream, format="PNG")
            stream.seek(0)
            options["surface"] = cairo.ImageSurface.create_from_png(stream)
        self.items[self.serial] = [kind, list(coordinates), options]
        self.area.queue_draw()
        return self.serial

    def create_line(self, *coordinates, **options):
        return self._create("line", coordinates, options)

    def create_polygon(self, *coordinates, **options):
        return self._create("polygon", coordinates, options)

    def create_rectangle(self, *coordinates, **options):
        return self._create("rectangle", coordinates, options)

    def create_oval(self, *coordinates, **options):
        return self._create("oval", coordinates, options)

    def create_text(self, *coordinates, **options):
        return self._create("text", coordinates, options)

    def create_image(self, *coordinates, **options):
        return self._create("image", coordinates, options)

    def coords(self, item, *coordinates):
        if coordinates:
            self.items[item][1] = list(coordinates)
            self.area.queue_draw()
        return self.items[item][1]

    def itemconfigure(self, item, **options):
        self.items[item][2].update(options)
        self.area.queue_draw()

    itemconfig = itemconfigure

    def delete(self, item):
        if item == "all":
            self.items.clear()
        else:
            self.items.pop(item, None)
        self.area.queue_draw()

    def tag_raise(self, item):
        self.items[item] = self.items.pop(item)
        self.area.queue_draw()

    @staticmethod
    def _color(context, value):
        color = Gdk.RGBA()
        if not color.parse(value):
            raise ValueError("Invalid pill color: " + value)
        context.set_source_rgba(color.red, color.green, color.blue, color.alpha)

    def draw(self, _area, context):
        context.set_operator(cairo.OPERATOR_SOURCE)
        context.set_source_rgba(0, 0, 0, 0)
        context.paint()
        context.set_operator(cairo.OPERATOR_OVER)
        for kind, coordinates, options in list(self.items.values()):
            if options.get("state") == "hidden":
                continue
            context.save()
            self._draw_item(context, kind, coordinates, options)
            context.restore()
        return False

    def _draw_item(self, context, kind, c, o):
        if kind == "image":
            context.set_source_surface(o["surface"], *c[:2])
            context.paint()
            return
        if kind == "text":
            layout = PangoCairo.create_layout(context)
            font = o.get("font", ("Sans", 8))
            if hasattr(font, "actual"):
                settings = font.actual()
                font = (settings["family"], settings["size"], settings["weight"])
            layout.set_font_description(Pango.FontDescription(" ".join(map(str, font))))
            layout.set_text(o.get("text", ""), -1)
            width, height = layout.get_pixel_size()
            context.move_to(c[0] if o.get("anchor") == "w" else c[0] - width / 2,
                            c[1] - height / 2)
            self._color(context, o.get("fill", "#000000"))
            PangoCairo.show_layout(context, layout)
            return
        context.new_path()
        if kind == "rectangle":
            context.rectangle(c[0], c[1], c[2] - c[0], c[3] - c[1])
        elif kind == "oval":
            rx, ry = max(0.01, (c[2] - c[0]) / 2), max(0.01, (c[3] - c[1]) / 2)
            context.save()
            context.translate(c[0] + rx, c[1] + ry)
            context.scale(rx, ry)
            context.arc(0, 0, 1, 0, 2 * math.pi)
            context.restore()
        else:
            points = list(zip(c[::2], c[1::2]))
            if not points:
                return
            context.move_to(*points[0])
            for point in points[1:]:
                context.line_to(*point)
            if kind == "polygon":
                context.close_path()
        fill = o.get("fill", "")
        if kind != "line" and fill:
            self._color(context, fill)
            context.fill_preserve()
        stroke = fill if kind == "line" else o.get("outline", "")
        if stroke:
            self._color(context, stroke)
            context.set_line_width(float(o.get("width", 1)))
            context.set_line_cap(cairo.LINE_CAP_ROUND if o.get("capstyle") == "round"
                                 else cairo.LINE_CAP_BUTT)
            context.stroke()
