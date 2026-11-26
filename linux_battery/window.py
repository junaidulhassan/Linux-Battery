from gi.repository import Adw, Gio, GLib, GObject, Gtk

from linux_battery import APP_ID, APP_NAME
from linux_battery.pages.advanced import AdvancedPage
from linux_battery.pages.battery import BatteryPage
from linux_battery.pages.charger import ChargerPage
from linux_battery.pages.history import HistoryPage
from linux_battery.pages.overview import OverviewPage
from linux_battery.pages.power import PowerPage

PAGES = (
    ("overview", "Overview", "view-grid-symbolic", OverviewPage),
    ("battery", "Battery", "battery-level-80-symbolic", BatteryPage),
    ("charger", "Charger", "ac-adapter-symbolic", ChargerPage),
    ("power", "Power", "power-profile-balanced-symbolic", PowerPage),
    ("history", "History", "document-open-recent-symbolic", HistoryPage),
    ("advanced", "Advanced", "preferences-system-details-symbolic", AdvancedPage),
)
NARROW_CONDITION = "max-width: 820sp"


def value_of(python_value, value_type):
    value = GObject.Value(value_type)
    value.set_value(python_value)
    return value


class MainWindow(Adw.ApplicationWindow):
    __gtype_name__ = "LinuxBatteryMainWindow"

    def __init__(self, application, hub, settings):
        super().__init__(application=application, title=APP_NAME, icon_name=APP_ID)
        self.hub = hub
        self.settings = settings
        self.set_default_size(settings.get("window_width"), settings.get("window_height"))
        self.set_size_request(360, 480)

        self.toasts = Adw.ToastOverlay()
        toolbar_view = Adw.ToolbarView()
        toolbar_view.set_top_bar_style(Adw.ToolbarStyle.RAISED_BORDER)
        self.stack = Adw.ViewStack()
        if hasattr(self.stack, "set_enable_transitions"):
            self.stack.set_enable_transitions(True)

        header = Adw.HeaderBar()
        title_box = Gtk.Box()
        self.switcher = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        self.window_title = Adw.WindowTitle(title=APP_NAME)
        self.window_title.set_visible(False)
        title_box.append(self.switcher)
        title_box.append(self.window_title)
        header.set_title_widget(title_box)

        refresh = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Refresh now (F5)", action_name="app.refresh")
        header.pack_start(refresh)
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Main menu", primary=True)
        menu_button.set_menu_model(self.build_menu())
        header.pack_end(menu_button)
        toolbar_view.add_top_bar(header)

        self.switcher_bar = Adw.ViewSwitcherBar(stack=self.stack)
        toolbar_view.add_bottom_bar(self.switcher_bar)

        self.pages = {}
        for name, title, icon, page_class in PAGES:
            page = page_class(hub, self.show_toast)
            self.stack.add_titled_with_icon(page, name, title, icon)
            self.pages[name] = page

        toolbar_view.set_content(self.stack)
        self.toasts.set_child(toolbar_view)
        self.set_content(self.toasts)

        breakpoint = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(NARROW_CONDITION))
        breakpoint.add_setter(self.switcher, "visible", value_of(False, bool))
        breakpoint.add_setter(self.window_title, "visible", value_of(True, bool))
        breakpoint.add_setter(self.switcher_bar, "reveal", value_of(True, bool))
        for page in self.pages.values():
            for target, property_name, value in page.narrow_setters():
                value_type = Gtk.Orientation if property_name == "orientation" else bool
                breakpoint.add_setter(target, property_name, value_of(value, value_type))
        self.add_breakpoint(breakpoint)

        for index, (name, *_rest) in enumerate(PAGES, start=1):
            action = Gio.SimpleAction.new(f"page-{name}", None)
            action.connect("activate", lambda _action, _parameter, page_name=name: self.stack.set_visible_child_name(page_name))
            self.add_action(action)
            application.set_accels_for_action(f"win.page-{name}", [f"<Control>{index}"])

        self.connect("notify::suspended", self.on_suspended_changed)
        self.connect("close-request", self.on_close_request)

    def build_menu(self):
        menu = Gio.Menu()
        export = Gio.Menu()
        export.append("Export History as CSV…", "app.export-csv")
        export.append("Export History as JSON…", "app.export-json")
        export.append("Create Battery Report…", "app.report")
        menu.append_section(None, export)
        general = Gio.Menu()
        general.append("Preferences", "app.preferences")
        general.append("Keyboard Shortcuts", "app.shortcuts")
        general.append(f"About {APP_NAME}", "app.about")
        menu.append_section(None, general)
        return menu

    def show_toast(self, message, button_label=None, callback=None, timeout=3):
        toast = Adw.Toast.new(GLib.markup_escape_text(message))
        toast.set_timeout(timeout)
        if button_label and callback:
            toast.set_button_label(button_label)
            toast.connect("button-clicked", lambda *_: callback())
        self.toasts.add_toast(toast)

    def on_suspended_changed(self, window, _):
        self.hub.set_background(self.is_suspended())

    def on_close_request(self, window):
        width, height = self.get_default_size()
        if not self.is_maximized() and width > 0 and height > 0:
            self.settings.set("window_width", width)
            self.settings.set("window_height", height)
        return False
