#!/usr/bin/env bash
#
# Make Freeda the TV's home screen, or put the stock launcher back.
#
# Android caps intent-filter priority at 0 for ordinary (non-privileged) apps
# (AOSP ComponentResolver.adjustPriority), so Freeda cannot outrank the stock
# launcher by declaring a higher priority. On this TCL build the HOME key is
# resolved by priority, so the only shell-available fix is to remove the two
# higher-priority home activities:
#
#   com.google.android.apps.tv.launcherx        priority 2  (Google TV home)
#   com.google.android.tungsten.setupwraith     priority 1  (SetupWizard recovery home)
#
# Disabling only the stock launcher is not enough: HOME then falls through to
# the SetupWizard recovery activity instead of Freeda.
#
# Usage:
#   ./scripts/set-default-launcher.sh status
#   ./scripts/set-default-launcher.sh apply
#   ./scripts/set-default-launcher.sh restore
#
# The serial can be overridden with ADB_SERIAL. `apply` is reversible; a factory
# reset also restores both system packages (it wipes package restrictions).
set -euo pipefail

SERIAL="${ADB_SERIAL:-192.168.1.5:5555}"
APP="com.fredomollo.radiowidget"
HOME_ACTIVITY="$APP/.LauncherActivity"
STOCK="com.google.android.apps.tv.launcherx"
STOCK_HOME="$STOCK/.home.VanillaModeHomeActivity"
SETUP="com.google.android.tungsten.setupwraith"

adb_() {
  adb -s "$SERIAL" "$@"
}

status() {
  echo "device: $SERIAL"
  echo
  echo "disabled packages:"
  adb_ shell pm list packages -d 2>/dev/null | grep -E "package:($STOCK|$SETUP)$" || echo "  (none)"
  echo
  echo "HOME candidates (resolved by priority):"
  adb_ shell cmd package query-activities \
    -a android.intent.action.MAIN -c android.intent.category.HOME 2>/dev/null |
    grep -E "priority=|name=" | sed 's/^/  /'
  echo
  echo "resolved HOME activity:"
  adb_ shell cmd package resolve-activity \
    -a android.intent.action.MAIN -c android.intent.category.HOME 2>/dev/null |
    grep -E "name=|priority=" | head -2 | sed 's/^/  /'
}

apply() {
  echo "setting Freeda as the preferred home..."
  adb_ shell cmd package set-home-activity --user 0 "$HOME_ACTIVITY"

  echo "disabling the SetupWizard recovery home (priority 1)..."
  adb_ shell pm disable-user --user 0 "$SETUP"

  echo "disabling the stock Google TV launcher (priority 2)..."
  adb_ shell pm disable-user --user 0 "$STOCK"

  echo
  status
  echo
  echo "Press HOME on the remote and confirm it lands on Freeda."
}

restore() {
  echo "re-enabling the stock Google TV launcher..."
  adb_ shell pm enable --user 0 "$STOCK"

  echo "re-enabling the SetupWizard..."
  adb_ shell pm enable --user 0 "$SETUP"

  echo "restoring the stock home preference..."
  adb_ shell cmd package set-home-activity --user 0 "$STOCK_HOME" || true

  echo
  status
}

case "${1:-status}" in
  apply) apply ;;
  restore) restore ;;
  status) status ;;
  *)
    echo "usage: $0 [apply|restore|status]" >&2
    exit 1
    ;;
esac