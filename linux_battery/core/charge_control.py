from pathlib import Path

from gi.repository import Gio, GLib

INSTALLED_HELPER = Path("/usr/libexec/linux-battery/linux-battery-helper")
SOURCE_HELPER = Path(__file__).resolve().parents[2] / "helper" / "linux-battery-helper"


def helper_command():
    if INSTALLED_HELPER.exists():
        return [str(INSTALLED_HELPER)]
    return ["/usr/bin/python3", str(SOURCE_HELPER)]


def run_helper(arguments, callback):
    try:
        process = Gio.Subprocess.new(
            ["pkexec", *helper_command(), *arguments],
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE,
        )
    except GLib.Error as error:
        callback(False, error.message)
        return

    def finished(source, task):
        try:
            _, output, _ = source.communicate_utf8_finish(task)
        except GLib.Error as error:
            callback(False, error.message)
            return
        status = source.get_exit_status()
        if status == 0:
            callback(True, None)
        elif status in (126, 127):
            callback(False, "Authorization was cancelled")
        else:
            callback(False, (output or "").strip() or f"Helper exited with status {status}")

    process.communicate_utf8_async(None, None, finished)


def apply_thresholds(battery_name, start, end, callback):
    run_helper(["thresholds", battery_name, str(int(start)), str(int(end))], callback)


def apply_charge_mode(battery_name, mode, callback):
    run_helper(["charge-mode", battery_name, mode], callback)
