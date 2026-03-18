#!/bin/bash
set -e

# Delayed Radio - Setup Script
# Run this on a fresh Raspberry Pi OS Lite installation:
#   sudo bash setup.sh

echo "========================================="
echo "  Delayed Radio - Setup"
echo "========================================="
echo ""

# Check we're running as root
if [ "$EUID" -ne 0 ]; then
    echo "Please run as root: sudo bash setup.sh"
    exit 1
fi

# ----------------------------------------
# 1. Install dependencies
# ----------------------------------------
echo "[1/6] Installing dependencies..."
apt-get update -qq
apt-get install -y -qq ffmpeg python3-yaml

# ----------------------------------------
# 2. Set up tmpfs mount for segments
# ----------------------------------------
echo "[2/6] Configuring tmpfs mount..."
FSTAB_LINE="tmpfs /tmp/streams tmpfs defaults,noatime,size=3G 0 0"

if ! grep -q "/tmp/streams" /etc/fstab; then
    echo "$FSTAB_LINE" >> /etc/fstab
    echo "  Added tmpfs entry to /etc/fstab"
else
    echo "  tmpfs entry already exists in /etc/fstab"
fi

mkdir -p /tmp/streams
mount -a 2>/dev/null || true
echo "  /tmp/streams mounted ($(df -h /tmp/streams | tail -1 | awk '{print $2}') available)"

# ----------------------------------------
# 3. Install application files
# ----------------------------------------
echo "[3/6] Installing application..."
INSTALL_DIR="/opt/delayed-radio"
mkdir -p "$INSTALL_DIR"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cp "$SCRIPT_DIR/stations.yaml" "$INSTALL_DIR/"
cp "$SCRIPT_DIR/capture.py" "$INSTALL_DIR/"
cp "$SCRIPT_DIR/server.py" "$INSTALL_DIR/"

chmod +x "$INSTALL_DIR/capture.py"
chmod +x "$INSTALL_DIR/server.py"

echo "  Installed to $INSTALL_DIR"

# ----------------------------------------
# 4. Install systemd services
# ----------------------------------------
echo "[4/6] Installing systemd services..."

# Create a mount unit so services can depend on tmpfs
cat > /etc/systemd/system/tmp-streams.mount << 'EOF'
[Unit]
Description=Tmpfs for Delayed Radio Segments

[Mount]
What=tmpfs
Where=/tmp/streams
Type=tmpfs
Options=defaults,noatime,size=3G

[Install]
WantedBy=multi-user.target
EOF

cp "$SCRIPT_DIR/radio-capture.service" /etc/systemd/system/
cp "$SCRIPT_DIR/radio-server.service" /etc/systemd/system/

systemctl daemon-reload
systemctl enable tmp-streams.mount
systemctl enable radio-capture.service
systemctl enable radio-server.service

echo "  Services installed and enabled"

# ----------------------------------------
# 5. Start everything
# ----------------------------------------
echo "[5/6] Starting services..."
systemctl start tmp-streams.mount
systemctl start radio-capture.service
systemctl start radio-server.service

# ----------------------------------------
# 6. Show status
# ----------------------------------------
echo "[6/6] Verifying..."
echo ""

sleep 2

if systemctl is-active --quiet radio-capture; then
    echo "  ✓ Capture service running"
else
    echo "  ✗ Capture service failed - check: journalctl -u radio-capture"
fi

if systemctl is-active --quiet radio-server; then
    echo "  ✓ Server running on port 8080"
else
    echo "  ✗ Server failed - check: journalctl -u radio-server"
fi

PI_IP=$(hostname -I | awk '{print $1}')
echo ""
echo "========================================="
echo "  Setup complete!"
echo "========================================="
echo ""
echo "  Status page:  http://${PI_IP}:8080/"
echo ""
echo "  Streams will be available after 7 hours of buffering."
echo "  Stream URLs:"

# Read station IDs from the YAML
python3 -c "
import yaml
with open('$INSTALL_DIR/stations.yaml') as f:
    config = yaml.safe_load(f)
for sid, info in config.get('stations', {}).items():
    print(f\"    {info.get('name', sid)}\")
    print(f\"      http://${PI_IP}:8080/{sid}/stream.m3u8\")
"

echo ""
echo "  Useful commands:"
echo "    journalctl -u radio-capture -f    # capture logs"
echo "    journalctl -u radio-server -f     # server logs"
echo "    curl http://localhost:8080/        # check status"
echo "    ls /tmp/streams/                   # see segments"
echo ""
echo "  To set up Cloudflare Tunnel for internet access,"
echo "  see the README."
echo ""
