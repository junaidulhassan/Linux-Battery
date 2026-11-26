from gi.repository import Gio

from linux_battery import APP_ID

PRIORITIES = {
    "low": Gio.NotificationPriority.LOW,
    "normal": Gio.NotificationPriority.NORMAL,
    "high": Gio.NotificationPriority.HIGH,
    "urgent": Gio.NotificationPriority.URGENT,
}


def send_notification(application, identifier, title, body, priority):
    notification = Gio.Notification.new(title)
    notification.set_body(body)
    notification.set_icon(Gio.ThemedIcon.new(APP_ID))
    notification.set_priority(PRIORITIES.get(priority, Gio.NotificationPriority.NORMAL))
    application.send_notification(f"linux-battery-{identifier}", notification)
