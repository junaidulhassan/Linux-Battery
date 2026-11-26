import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import linux_battery.main
from gi.repository import Adw, GLib, Graphene, Gtk

from linux_battery.app import LinuxBatteryApplication
from linux_battery.window import PAGES

OUTPUT = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/linux-battery-captures")
WIDTH = int(sys.argv[2]) if len(sys.argv) > 2 else 1240
HEIGHT = int(sys.argv[3]) if len(sys.argv) > 3 else 900
FIRST_DELAY_MS = 4500
STEP_MS = 2600


def capture(widget, path):
    width, height = widget.get_width(), widget.get_height()
    snapshot = Gtk.Snapshot()
    Gtk.WidgetPaintable.new(widget).snapshot(snapshot, width, height)
    node = snapshot.to_node()
    if node is None:
        return
    texture = widget.get_native().get_renderer().render_texture(node, Graphene.Rect().init(0, 0, width, height))
    texture.save_to_png(str(path))
    print("captured", path)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    application = LinuxBatteryApplication()
    steps = []
    for scheme in ("light", "dark"):
        for name, *_ in PAGES:
            steps.append((scheme, name))

    def run_step(index):
        window = application.window
        if index > 0:
            scheme, name = steps[index - 1]
            capture(window, OUTPUT / f"{scheme}-{name}.png")
        if index >= len(steps):
            application.quit()
            return GLib.SOURCE_REMOVE
        scheme, name = steps[index]
        Adw.StyleManager.get_default().set_color_scheme(
            Adw.ColorScheme.FORCE_DARK if scheme == "dark" else Adw.ColorScheme.FORCE_LIGHT)
        window.stack.set_visible_child_name(name)
        GLib.timeout_add(STEP_MS, run_step, index + 1)
        return GLib.SOURCE_REMOVE

    def on_activate(app):
        app.window.unmaximize()
        app.window.set_default_size(WIDTH, HEIGHT)
        GLib.timeout_add(FIRST_DELAY_MS, run_step, 0)

    application.connect_after("activate", on_activate)
    application.run([sys.argv[0]])


if __name__ == "__main__":
    main()
