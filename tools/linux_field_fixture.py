"""Private GTK text fields for AT-SPI tests; never used by the app."""
import sys

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

window = Gtk.Window(title="Flow State private accessibility test")
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
window.add(box)
fields = {}
for name in ("public", "other", "password"):
    entry = Gtk.Entry()
    entry.set_text("test fixture " + name)
    entry.set_visibility(name != "password")
    box.pack_start(entry, True, True, 0)
    fields[name] = entry
window.connect("destroy", Gtk.main_quit)
window.show_all()


def select(name):
    window.present()
    fields[name].grab_focus()
    fields[name].select_region(5, 12)


def command(source, condition):
    line = sys.stdin.readline().strip()
    if line not in fields:
        Gtk.main_quit()
        return False
    select(line)
    return True


GLib.io_add_watch(sys.stdin, GLib.IO_IN, command)
select("public")
print("ready", flush=True)
Gtk.main()
