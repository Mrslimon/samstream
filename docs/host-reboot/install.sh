#!/bin/bash
# Run ON the Ubuntu server:  cd <this folder> && sudo bash install.sh
set -e
install -m 755 ha-reboot.sh /usr/local/sbin/ha-reboot.sh
install -m 644 ha-reboot.service ha-reboot.path /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now ha-reboot.path
systemctl status ha-reboot.path --no-pager | head -5
