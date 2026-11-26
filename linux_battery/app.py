import threading
import time
from pathlib import Path

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from linux_battery import APP_ID, APP_NAME, AUTHOR, AUTHOR_TITLE, VERSION
from linux_battery.core import exporter
from linux_battery.core.notifications import send_notification
from linux_battery.core.settings import Settings
from linux_battery.core.system_metrics import static_system_details
from linux_battery.data_hub import DataHub

PACKAGE_DIR = Path(__file__).resolve().parent
SOURCE_ICONS = PACKAGE_DIR.parent / "data" / "icons"
SHORTCUTS = (
    ("Navigation", (("Overview … Advanced", "<Control>1"), ("Refresh now", "F5"))),
    ("General", (("Preferences", "<Control>comma"), ("Keyboard shortcuts", "<Control>question"), ("Quit", "<Control>q"))),
)


class LinuxBatteryApplication(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.settings = None
        self.hub = None
        self.window = None
        self.dark_provider = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        GLib.set_application_name(APP_NAME)
        self.settings = Settings()
        display = Gdk.Display.get_default()
        if SOURCE_ICONS.exists():
            Gtk.IconTheme.get_for_display(display).add_search_path(str(SOURCE_ICONS))
        self.load_styles(display)
        self.hub = DataHub(self.settings, self.notify_from_thread)
        self.install_actions()
        self.hub.start()

    def load_styles(self, display):
        provider = Gtk.CssProvider()
        provider.load_from_path(str(PACKAGE_DIR / "style.css"))
        Gtk.StyleContext.add_provider_for_display(display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.dark_provider = Gtk.CssProvider()
        self.dark_provider.load_from_path(str(PACKAGE_DIR / "style-dark.css"))
        manager = Adw.StyleManager.get_default()
        manager.connect("notify::dark", lambda *_: self.apply_dark_styles(display))
        self.apply_dark_styles(display)

    def apply_dark_styles(self, display):
        if Adw.StyleManager.get_default().get_dark():
            Gtk.StyleContext.add_provider_for_display(display, self.dark_provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        else:
            Gtk.StyleContext.remove_provider_for_display(display, self.dark_provider)

    def install_actions(self):
        actions = (
            ("refresh", lambda *_: self.hub.poll(force_sample=True), ["F5", "<Control>r"]),
            ("export-csv", lambda *_: self.export("csv"), []),
            ("export-json", lambda *_: self.export("json"), []),
            ("report", lambda *_: self.export("report"), ["<Control>p"]),
            ("preferences", lambda *_: self.show_preferences(), ["<Control>comma"]),
            ("shortcuts", lambda *_: self.show_shortcuts(), ["<Control>question"]),
            ("about", lambda *_: self.show_about(), []),
            ("quit", lambda *_: self.quit_application(), ["<Control>q"]),
        )
        for name, callback, accelerators in actions:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            if accelerators:
                self.set_accels_for_action(f"app.{name}", accelerators)

    def do_activate(self):
        if not self.window:
            from linux_battery.window import MainWindow

            self.window = MainWindow(self, self.hub, self.settings)
        self.window.present()

    def do_shutdown(self):
        if self.hub:
            self.hub.shutdown()
        Adw.Application.do_shutdown(self)

    def quit_application(self):
        if self.window:
            self.window.close()
        self.quit()

    def notify_from_thread(self, identifier, title, body, priority):
        GLib.idle_add(lambda: send_notification(self, identifier, title, body, priority) or GLib.SOURCE_REMOVE)

    def show_preferences(self):
        from linux_battery.preferences import PreferencesDialog

        PreferencesDialog(self.settings, self.hub).present(self.window)

    def show_shortcuts(self):
        if not hasattr(Adw, "ShortcutsDialog"):
            self.window.show_toast("F5 refresh · Ctrl+1–6 switch pages · Ctrl+, preferences · Ctrl+Q quit", timeout=6)
            return
        dialog = Adw.ShortcutsDialog()
        for title, items in SHORTCUTS:
            section = Adw.ShortcutsSection(title=title)
            for item_title, accelerator in items:
                section.add(Adw.ShortcutsItem.new(item_title, accelerator))
            dialog.add(section)
        dialog.present(self.window)

    def show_about(self):
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=VERSION,
            developer_name=AUTHOR,
            developers=[f"{AUTHOR}, {AUTHOR_TITLE}"],
            designers=[AUTHOR],
            comments=f"Battery, charger and power insights for Ubuntu and GNOME.\n\nCreated by {AUTHOR}, {AUTHOR_TITLE}.",
            copyright=f"© 2026 {AUTHOR}",
        )
        about.present(self.window)

    def export(self, kind):
        if not self.hub.snapshot:
            return
        stamp = time.strftime("%Y%m%d-%H%M")
        names = {"csv": f"battery-history-{stamp}.csv", "json": f"battery-history-{stamp}.json", "report": f"battery-report-{stamp}.html"}
        dialog = Gtk.FileDialog(title="Battery Report" if kind == "report" else "Export History", initial_name=names[kind])

        def chosen(source, result):
            try:
                file = source.save_finish(result)
            except GLib.Error:
                return
            if file:
                threading.Thread(target=self.write_export, args=(kind, file.get_path()), daemon=True).start()

        dialog.save(self.window, None, chosen)

    def write_export(self, kind, path):
        try:
            if kind == "csv":
                count = exporter.export_csv(self.hub.store, path)
                message = f"Exported {count:,} samples"
            elif kind == "json":
                count = exporter.export_json(self.hub.store, self.hub.snapshot, path)
                message = f"Exported {count:,} samples"
            else:
                exporter.export_report(self.hub.store, self.hub.snapshot, self.hub.assessment, static_system_details(), path)
                message = "Battery report created"
        except OSError as error:
            GLib.idle_add(lambda: self.window.show_toast(f"Export failed: {error}") or GLib.SOURCE_REMOVE)
            return

        def done():
            self.window.show_toast(message, "Open", lambda: Gtk.FileLauncher.new(Gio.File.new_for_path(path)).launch(self.window, None, None), 5)
            return GLib.SOURCE_REMOVE

        GLib.idle_add(done)
