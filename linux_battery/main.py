import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Pango", "1.0")

BACKGROUND_FLAG = "--background"


def main(argv):
    arguments = [argument for argument in argv if argument != BACKGROUND_FLAG]
    if BACKGROUND_FLAG in argv:
        from linux_battery.monitor_service import MonitorService

        return MonitorService().run(arguments)
    from linux_battery.app import LinuxBatteryApplication

    return LinuxBatteryApplication().run(arguments)
