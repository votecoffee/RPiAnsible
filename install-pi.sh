#!/usr/bin/env bash
set -euo pipefail
if [[ $(id -u) == 0 ]]; then
    echo 'Run this as the regular Pi account used for SSH.' >&2
    exit 1
fi
umask 077
source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
agent_dir="$HOME/.local/lib/rpiansible"
data_dir="$HOME/.local/share/rpiansible"
unit_dir="$HOME/.config/systemd/user"
install -d "$agent_dir" "$data_dir" "$unit_dir"
if [[ ! -e "$agent_dir/pi_agent.py" ]]; then
    install -m 600 "$source_dir/pi_agent.py" "$agent_dir/pi_agent.py"
fi
if [[ ! -x "$data_dir/venv/bin/python" ]]; then
    python3 -m venv --system-site-packages "$data_dir/venv"
fi

cat > "$unit_dir/sensor-station.service" <<'UNIT'
[Unit]
Description=Raspberry Pi Sensor Station
StartLimitIntervalSec=60
StartLimitBurst=4

[Service]
Type=exec
WorkingDirectory=%h/.local/share/rpiansible/current
Environment=PYTHONUNBUFFERED=1
Environment=SENSOR_STATION_CONFIG=%h/.local/share/rpiansible/config.json
ExecStart="%h/.local/share/rpiansible/venv/bin/python" "%h/.local/share/rpiansible/current/main.py"
Restart=on-failure
RestartSec=5
TimeoutStopSec=45
NoNewPrivileges=yes

[Install]
WantedBy=default.target
UNIT
sudo loginctl enable-linger "$(id -un)"
systemctl --user daemon-reload
echo 'Agent installed. Use the Windows GUI to deploy and start your application.'
