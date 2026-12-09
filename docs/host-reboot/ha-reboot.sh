#!/bin/bash
# Run by systemd when Home Assistant drops /srv/hamain/Home/config/reboot_request.
# Only honours a FRESH request (< 5 min old) so a stale file can never cause a reboot loop.
F=/srv/hamain/Home/config/reboot_request
[ -f "$F" ] || exit 0
age=$(( $(date +%s) - $(stat -c %Y "$F") ))
rm -f "$F"
if [ "$age" -lt 300 ]; then
  logger -t ha-reboot "scheduled restart requested by Home Assistant (age ${age}s)"
  /sbin/shutdown -r +1 "Scheduled restart requested by Home Assistant"
else
  logger -t ha-reboot "ignored stale reboot request (age ${age}s)"
fi
