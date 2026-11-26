# Linux-Battery

An advanced battery, charger, and power monitor for Ubuntu, built with GTK 4 and libadwaita so it looks native on GNOME.

Created by **Junaid Ul Hassan**, Professional Software Engineer.

<p align="center"><img src="data/icons/hicolor/scalable/apps/io.github.linuxbattery.LinuxBattery.svg" width="128" alt="Linux-Battery logo"></p>

## Features

| Page | What it shows |
|---|---|
| **Overview** | Animated charge gauge with a charge-limit marker; status, time remaining, health grade, power source and profile; eight live stat tiles; 30-minute charge and power charts; a health score with personalised tips |
| **Battery** | Manufacturer, model, serial, chemistry and driver; design vs. full capacity in Wh and mAh; health, wear and capacity lost; cycle count; voltage, current, power and temperature; **charge-limit control** (UPower switch, start/stop thresholds, presets) and firmware **charging mode** |
| **Charger** | Charging power, speed class and time to full; one card per adapter (AC and each USB-C port) with supported and negotiated USB-PD protocols, voltage and current ranges, and max power; charging statistics; connection history with session lengths |
| **Power** | Power profile switcher (Power Saver, Balanced, Performance); battery and CPU package power; CPU temperature, frequency and load; screen brightness; live power, voltage, current and RAPL charts; daily and weekly energy use; battery-vs-AC time split; top energy-consuming apps |
| **History** | 1 h, 24 h, 7 d, 30 d and all-time ranges; interactive charts (scroll to zoom, drag to pan, double-click to reset) for charge, power, voltage and temperature; a daily capacity-health trend; an event log |
| **Advanced** | Every raw `/sys/class/power_supply` attribute, all UPower device properties, system and firmware details, RAPL counters, and database stats; one-click copy of everything |

Also included:

- **Background monitor**: a small service that starts at login, records a sample every 30 s to a local SQLite database, and sends notifications. It covers low and critical battery, charge limit reached, high temperature, and unusual drain (compared with your 7-day average).
- **Exports**: CSV, JSON, and a self-contained HTML **battery report** that you can print to PDF.
- **First-run history**: imports UPower's last 7 days, so the charts aren't empty when you first open the app.
- **Efficiency**: sysfs polling runs on a worker thread. Charts are drawn by GTK's GPU renderer (GSK) and only redraw while visible. Process sampling runs only while the Power page is open. Polling slows to every 15 s when the window is minimised.

## Requirements

Ubuntu 24.04 LTS or newer (GTK ≥ 4.14, libadwaita ≥ 1.5). Some features light up on newer releases: the segmented toggle groups, page cross-fades, accent colours, and the shortcuts dialog.

## Install

```bash
./packaging/build-deb.sh
sudo apt install ./build/linux-battery_1.0.1_all.deb
```

Then open **Linux-Battery** from the app grid, or run `linux-battery`.

## Run from source

```bash
/usr/bin/python3 -m linux_battery               # the app
/usr/bin/python3 -m linux_battery --background  # the background monitor only
```

Use the system Python (`/usr/bin/python3`). A conda or pyenv interpreter won't have PyGObject.

## Keyboard shortcuts

| Keys | Action |
|---|---|
| `Ctrl+1` … `Ctrl+6` | Switch pages |
| `F5` / `Ctrl+R` | Refresh now |
| `Ctrl+P` | Create battery report |
| `Ctrl+,` | Preferences |
| `Ctrl+?` | Keyboard shortcuts |
| `Ctrl+Q` | Quit |

## Project layout

```
linux_battery/
  core/        data layer: sysfs reader, UPower D-Bus client, SQLite history,
               alerts and recorder, analytics, exports, charge control
  widgets/     GSK-drawn gauge, charts and share bar; stat tiles and rows
  pages/       Overview, Battery, Charger, Power, History, Advanced
  app.py       Adw.Application, actions, exports, dialogs
  window.py    main window, view switcher, responsive breakpoint
  monitor_service.py   headless background recorder
helper/        root helper for charge thresholds (run through pkexec)
data/          desktop entries, AppStream metainfo, polkit policy, icons
packaging/     launcher and .deb build script
tools/         capture.py renders every page to PNG for visual checks
```

## Data and privacy

Everything stays on your machine:

- **History**: `~/.local/share/linux-battery/history.db`
- **Settings**: `~/.config/linux-battery/settings.json`

Nothing is sent over the network.

## Notes

- **CPU package power** comes from Intel RAPL counters. Recent kernels restrict these to root, to block power side-channel attacks, so the tile shows "Restricted" by default.
- **Charge thresholds** are written by `linux-battery-helper` through `pkexec`. The helper validates every input and writes only to the battery's own `charge_control_*` and `charge_types` files. The UPower switch toggles UPower's own threshold management.
- **Cycle count** shows "Not reported" when the firmware returns 0, which many Dell and Lenovo models do.

## Author

**Junaid Ul Hassan**, Professional Software Engineer. Linux-Battery was designed and created by Junaid Ul Hassan, and all credit for the software goes to him.
