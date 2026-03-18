# Delayed Radio

Captures live BBC radio HLS streams on a Raspberry Pi and rebroadcasts them on a 7-hour delay as standard HLS streams. Any device on your network (or the internet, via Cloudflare Tunnel) can tune in with VLC, mpv, or any HLS-capable player.

## Requirements

- Raspberry Pi 4 (4GB or 8GB model)
- Raspberry Pi OS Lite (64-bit recommended)
- Network connection
- SSH access

## Quick Start

1. Copy this entire `delayed-radio` folder to your Pi (via SCP, USB, etc.):

```bash
scp -r delayed-radio/ pi@<your-pi-ip>:~/
```

2. SSH in and run the setup script:

```bash
ssh pi@<your-pi-ip>
cd ~/delayed-radio
sudo bash setup.sh
```

3. Wait 7 hours for the buffer to fill. Check progress at any time:

```bash
curl http://localhost:8080/
```

4. Once buffered, open a stream in any player:

```bash
# VLC
vlc http://<pi-ip>:8080/bbc_radio_one/stream.m3u8

# mpv
mpv http://<pi-ip>:8080/bbc_radio_one/stream.m3u8

# ffplay
ffplay http://<pi-ip>:8080/bbc_radio_one/stream.m3u8
```

## Stream URLs

| Station | URL |
|---------|-----|
| BBC Radio 1 | `http://<pi-ip>:8080/bbc_radio_one/stream.m3u8` |
| BBC Radio 2 | `http://<pi-ip>:8080/bbc_radio_two/stream.m3u8` |
| BBC Radio 3 | `http://<pi-ip>:8080/bbc_radio_three/stream.m3u8` |
| BBC Radio 4 | `http://<pi-ip>:8080/bbc_radio_fourfm/stream.m3u8` |
| BBC Radio 5 Live | `http://<pi-ip>:8080/bbc_radio_five_live/stream.m3u8` |
| BBC 6 Music | `http://<pi-ip>:8080/bbc_6music/stream.m3u8` |

## How It Works

```
BBC HLS Stream  ──►  ffmpeg  ──►  /tmp/streams/<station>/1742302800.ts
                     (copy)       /tmp/streams/<station>/1742302810.ts
                                  /tmp/streams/<station>/1742302820.ts
                                  ...

Player request  ──►  server.py  ──►  generates .m3u8 playlist
                                     pointing to segments from
                                     7 hours ago
```

- **capture.py** runs one ffmpeg process per station. Each writes 10-second `.ts` segments named by Unix timestamp. If a stream drops, ffmpeg is automatically restarted.
- **server.py** handles HTTP requests. When a player requests `stream.m3u8`, it finds segments from 7 hours ago and returns a standard HLS playlist. The player polls this URL every few seconds to get the next batch of segments — standard live HLS behavior.
- **Segments are stored in tmpfs** (a RAM disk at `/tmp/streams`), so there's zero SD card wear. The buffer uses about 2.4GB of RAM for all 6 stations.
- **Segments older than 7.5 hours are automatically deleted** by the capture process.

## Adding or Changing Stations

Edit `/opt/delayed-radio/stations.yaml`, then restart the capture service:

```bash
sudo nano /opt/delayed-radio/stations.yaml
sudo systemctl restart radio-capture
```

The station ID (the YAML key) becomes the URL path. Use lowercase with underscores, no spaces.

## Cloudflare Tunnel Setup (Internet Access)

This lets you access your streams from anywhere via a URL like `https://radio.yourdomain.com/bbc_radio_one/stream.m3u8`.

### Prerequisites

- A domain name (buy from any registrar)
- A free Cloudflare account with your domain added (Cloudflare walks you through changing your nameservers when you add a site — this can take up to 24 hours to propagate)

### Step 1: Install cloudflared

```bash
# Download the ARM64 package (for Pi OS 64-bit)
curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64.deb -o cloudflared.deb
sudo dpkg -i cloudflared.deb
rm cloudflared.deb
```

If you're running 32-bit Pi OS, replace `arm64` with `arm` in the URL above.

### Step 2: Authenticate

```bash
cloudflared tunnel login
```

This prints a URL. Open it in a browser on any device, log in to Cloudflare, and select your domain. A certificate is saved to the Pi automatically.

### Step 3: Create the tunnel

```bash
cloudflared tunnel create radio
```

This creates the tunnel and outputs a tunnel ID (a UUID like `abcd1234-...`). Note this ID.

### Step 4: Configure the tunnel

Create the config file:

```bash
mkdir -p ~/.cloudflared
nano ~/.cloudflared/config.yml
```

Paste this, replacing `YOUR_TUNNEL_ID` and `yourdomain.com`:

```yaml
tunnel: YOUR_TUNNEL_ID
credentials-file: /home/pi/.cloudflared/YOUR_TUNNEL_ID.json

ingress:
  - hostname: radio.yourdomain.com
    service: http://localhost:8080
  - service: http_status:404
```

### Step 5: Create DNS record

```bash
cloudflared tunnel route dns radio radio.yourdomain.com
```

### Step 6: Test it

```bash
cloudflared tunnel run radio
```

In another terminal (or from any device):

```bash
curl https://radio.yourdomain.com/
```

You should see the station list and buffer status.

### Step 7: Install as a system service

```bash
sudo cloudflared service install
sudo systemctl enable cloudflared
sudo systemctl start cloudflared
```

The tunnel now starts automatically on boot. Your streams are available at:

```
https://radio.yourdomain.com/bbc_radio_one/stream.m3u8
https://radio.yourdomain.com/bbc_radio_two/stream.m3u8
...
```

## Troubleshooting

**Check service status:**

```bash
sudo systemctl status radio-capture
sudo systemctl status radio-server
```

**View logs:**

```bash
# Live capture logs
journalctl -u radio-capture -f

# Server logs
journalctl -u radio-server -f
```

**Check segment storage:**

```bash
# How much RAM is the buffer using?
df -h /tmp/streams

# How many segments per station?
for d in /tmp/streams/*/; do echo "$(basename $d): $(ls $d | wc -l) segments"; done

# Oldest and newest segment for a station
ls /tmp/streams/bbc_radio_one/ | sort -n | head -1
ls /tmp/streams/bbc_radio_one/ | sort -n | tail -1
```

**A stream isn't capturing:**

Check ffmpeg can reach the source URL:

```bash
ffmpeg -i "PASTE_URL_HERE" -t 5 -c copy /tmp/test.ts
```

If this fails, the source URL may have changed. BBC occasionally updates stream paths.

**Players can't connect:**

Make sure port 8080 is accessible. On the Pi, test locally first:

```bash
curl http://localhost:8080/bbc_radio_one/stream.m3u8
```

**Ran out of RAM:**

Check usage with `free -h`. If the buffer is too large, either reduce the number of stations or switch from tmpfs to a USB drive. To use a USB drive, change the fstab entry from `tmpfs` to your drive's partition and update the mount point.

## Stopping / Uninstalling

```bash
# Stop services
sudo systemctl stop radio-capture radio-server

# Disable from boot
sudo systemctl disable radio-capture radio-server

# Remove files
sudo rm /etc/systemd/system/radio-capture.service
sudo rm /etc/systemd/system/radio-server.service
sudo rm /etc/systemd/system/tmp-streams.mount
sudo rm -rf /opt/delayed-radio

# Remove tmpfs entry from /etc/fstab (edit manually)
sudo nano /etc/fstab

sudo systemctl daemon-reload
```
