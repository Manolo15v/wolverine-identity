#!/usr/bin/env bash
# dext observability helpers — inspect the driver's state, logs, and HID/USB
# publication. Source: docs/DEXT_SESSION_2026-07-05.md, "Observability".
#
# NOTE: always use /usr/bin/log — the user's zsh profile shadows `log` with an
# alias, which silently breaks unified-log queries.
#
# Usage: ./observe.sh <command>
#   state     dext activation state (systemextensionsctl)
#   logs      last 5m of driver logs
#   stream    live driver log stream (Ctrl-C to stop)
#   ioreg     device's IOKit registry tree
#   hid       HID publication row for the controller
#   crashes   recent dext crash reports (.ips)
#   all       state + logs + hid (a quick health snapshot)
set -euo pipefail

PRED='composedMessage CONTAINS "openwolverine:"'
DEVICE="Razer Wolverine V3 Tournament Edition"

cmd_state()   { systemextensionsctl list; }
cmd_logs()    { /usr/bin/log show --last 5m --info --predicate "$PRED"; }
cmd_stream()  { /usr/bin/log stream --info --predicate "$PRED"; }
cmd_ioreg()   { ioreg -l -w0 -r -n "$DEVICE"; }
cmd_hid()     { hidutil list | grep -i 1532 || echo "(no HID row for 1532)"; }
cmd_crashes() { ls -t /Library/Logs/DiagnosticReports/ | grep -i wolverine || echo "(no crash reports)"; }
cmd_all()     { cmd_state; echo; cmd_logs; echo; cmd_hid; }

case "${1:-}" in
  state)   cmd_state ;;
  logs)    cmd_logs ;;
  stream)  cmd_stream ;;
  ioreg)   cmd_ioreg ;;
  hid)     cmd_hid ;;
  crashes) cmd_crashes ;;
  all)     cmd_all ;;
  *) sed -n '2,20p' "$0"; exit 1 ;;
esac
