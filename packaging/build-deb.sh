#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_ID="io.github.linuxbattery.LinuxBattery"
PACKAGE="linux-battery"
VERSION="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$ROOT/linux_battery/__init__.py")"
BUILD="$ROOT/build"
WORK="$(mktemp -d)"
STAGE="$WORK/${PACKAGE}_${VERSION}_all"
OUTPUT="$BUILD/${PACKAGE}_${VERSION}_all.deb"
trap 'rm -rf "$WORK"' EXIT
ICON_SIZES=(16 24 32 48 64 128 256 512)

rm -f "$OUTPUT"
mkdir -p "$BUILD" "$STAGE/DEBIAN" "$STAGE/usr/lib/$PACKAGE"

rsync -a --exclude '__pycache__' --exclude '*.pyc' "$ROOT/linux_battery" "$STAGE/usr/lib/$PACKAGE/"
install -Dm755 "$ROOT/packaging/linux-battery" "$STAGE/usr/bin/linux-battery"
install -Dm755 "$ROOT/helper/linux-battery-helper" "$STAGE/usr/libexec/$PACKAGE/linux-battery-helper"
install -Dm644 "$ROOT/data/$APP_ID.desktop" "$STAGE/usr/share/applications/$APP_ID.desktop"
install -Dm644 "$ROOT/data/$APP_ID.Monitor.desktop" "$STAGE/usr/share/applications/$APP_ID.Monitor.desktop"
install -Dm644 "$ROOT/data/$APP_ID.Monitor.desktop" "$STAGE/etc/xdg/autostart/$APP_ID.Monitor.desktop"
install -Dm644 "$ROOT/data/$APP_ID.metainfo.xml" "$STAGE/usr/share/metainfo/$APP_ID.metainfo.xml"
install -Dm644 "$ROOT/data/$APP_ID.policy" "$STAGE/usr/share/polkit-1/actions/$APP_ID.policy"
install -Dm644 "$ROOT/data/icons/hicolor/scalable/apps/$APP_ID.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/$APP_ID.svg"
install -Dm644 "$ROOT/data/icons/hicolor/symbolic/apps/$APP_ID-symbolic.svg" "$STAGE/usr/share/icons/hicolor/symbolic/apps/$APP_ID-symbolic.svg"
install -Dm644 "$ROOT/README.md" "$STAGE/usr/share/doc/$PACKAGE/README.md"

/usr/bin/python3 - "$ROOT/data/icons/hicolor/scalable/apps/$APP_ID.svg" "$STAGE/usr/share/icons/hicolor" "$APP_ID" "${ICON_SIZES[@]}" <<'PYTHON'
import sys
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

source, target, app_id, *sizes = sys.argv[1:]
for size in map(int, sizes):
    directory = Path(target) / f"{size}x{size}" / "apps"
    directory.mkdir(parents=True, exist_ok=True)
    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(source, size, size)
    pixbuf.savev(str(directory / f"{app_id}.png"), "png", [], [])
PYTHON

INSTALLED_SIZE="$(du -sk --exclude=DEBIAN "$STAGE" | cut -f1)"

cat > "$STAGE/DEBIAN/control" <<EOF
Package: $PACKAGE
Version: $VERSION
Section: utils
Priority: optional
Architecture: all
Installed-Size: $INSTALLED_SIZE
Depends: python3 (>= 3.10), python3-gi (>= 3.42), gir1.2-gtk-4.0 (>= 4.14), gir1.2-adw-1 (>= 1.5), gir1.2-graphene-1.0, upower, pkexec | policykit-1
Recommends: power-profiles-daemon | tuned-ppd
Maintainer: Junaid Ul Hassan <noreply@linux-battery.invalid>
Description: Advanced battery, charger and power monitor for GNOME
 Linux-Battery shows battery health, wear, cycle count, capacity, live
 power, voltage and current charts, AC and USB-C charger details,
 power profiles, charge limit control and long-term history in a native
 GTK 4 and libadwaita interface. A lightweight background monitor
 records history and sends smart battery notifications.
 .
 Created by Junaid Ul Hassan, Professional Software Engineer.
EOF

cat > "$STAGE/DEBIAN/conffiles" <<EOF
/etc/xdg/autostart/$APP_ID.Monitor.desktop
EOF

cat > "$STAGE/DEBIAN/postinst" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "configure" ]; then
    python3 -m compileall -q /usr/lib/linux-battery/linux_battery >/dev/null 2>&1 || true
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
fi
exit 0
EOF

cat > "$STAGE/DEBIAN/prerm" <<'EOF'
#!/bin/sh
set -e
find /usr/lib/linux-battery -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true
exit 0
EOF

cat > "$STAGE/DEBIAN/postrm" <<'EOF'
#!/bin/sh
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    if command -v gtk-update-icon-cache >/dev/null 2>&1; then
        gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database -q /usr/share/applications || true
    fi
fi
exit 0
EOF

chmod 755 "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/prerm" "$STAGE/DEBIAN/postrm"
find "$STAGE" -type d -exec chmod 755 {} +
find "$STAGE/usr/lib" "$STAGE/usr/share" "$STAGE/etc" -type f -exec chmod 644 {} +

dpkg-deb --build --root-owner-group -Zxz "$STAGE" "$WORK/package.deb" >/dev/null
cp "$WORK/package.deb" "$OUTPUT"
echo "Built $OUTPUT"
