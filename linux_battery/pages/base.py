from gi.repository import Gtk

from linux_battery.widgets.components import stagger


class Page(Gtk.Box):
    __gtype_name__ = "LinuxBatteryPage"

    def __init__(self, hub, toast):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.hub = hub
        self.toast = toast
        self.entrance_targets = []
        self.entered = False
        hub.connect("updated", self.on_hub_updated)
        self.connect("map", self.on_map)

    def on_hub_updated(self, hub):
        if self.get_mapped() and hub.snapshot:
            self.refresh()

    def on_map(self, widget):
        if self.hub.snapshot:
            self.refresh()
        if not self.entered and self.entrance_targets:
            self.entered = True
            stagger(self.entrance_targets)

    def refresh(self):
        pass

    def narrow_setters(self):
        return []
