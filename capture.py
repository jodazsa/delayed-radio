#!/usr/bin/env python3
"""
capture.py - Captures live HLS streams and writes time-stamped segments.

Launches one ffmpeg process per station defined in stations.yaml.
Automatically restarts ffmpeg if a stream drops.
Cleans up segments older than the retention period.
"""

import os
import sys
import time
import signal
import subprocess
import threading
import yaml

SEGMENTS_DIR = "/tmp/streams"
CONFIG_PATH = "/opt/delayed-radio/stations.yaml"
SEGMENT_DURATION = 10  # seconds
RETENTION_SECONDS = 7.5 * 3600  # 7.5 hours (7h buffer + 30min margin)
CLEANUP_INTERVAL = 60  # run cleanup every 60 seconds
RESTART_DELAY = 5  # seconds to wait before restarting a failed ffmpeg

shutdown_event = threading.Event()


def load_config():
    with open(CONFIG_PATH, "r") as f:
        return yaml.safe_load(f)


def capture_station(station_id, url):
    """Run ffmpeg in a loop for one station, restarting on failure."""
    station_dir = os.path.join(SEGMENTS_DIR, station_id)
    os.makedirs(station_dir, exist_ok=True)

    while not shutdown_event.is_set():
        segment_pattern = os.path.join(station_dir, "%s.ts")
        cmd = [
            "ffmpeg",
            "-loglevel", "warning",
            "-reconnect", "1",
            "-reconnect_streamed", "1",
            "-reconnect_delay_max", "30",
            "-i", url,
            "-c", "copy",
            "-f", "segment",
            "-segment_time", str(SEGMENT_DURATION),
            "-strftime", "1",
            segment_pattern,
        ]

        print(f"[{station_id}] Starting capture", flush=True)
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            while not shutdown_event.is_set():
                try:
                    proc.wait(timeout=1)
                    # Process exited
                    stderr = proc.stderr.read().decode(errors="replace")
                    print(f"[{station_id}] ffmpeg exited (code {proc.returncode}): {stderr[:200]}", flush=True)
                    break
                except subprocess.TimeoutExpired:
                    continue
        except Exception as e:
            print(f"[{station_id}] Error: {e}", flush=True)

        if not shutdown_event.is_set():
            print(f"[{station_id}] Restarting in {RESTART_DELAY}s...", flush=True)
            shutdown_event.wait(RESTART_DELAY)


def cleanup_old_segments():
    """Periodically remove segments older than the retention period."""
    while not shutdown_event.is_set():
        cutoff = time.time() - RETENTION_SECONDS
        try:
            for station_id in os.listdir(SEGMENTS_DIR):
                station_dir = os.path.join(SEGMENTS_DIR, station_id)
                if not os.path.isdir(station_dir):
                    continue
                for filename in os.listdir(station_dir):
                    if not filename.endswith(".ts"):
                        continue
                    try:
                        ts = int(filename[:-3])
                        if ts < cutoff:
                            os.remove(os.path.join(station_dir, filename))
                    except (ValueError, OSError):
                        continue
        except Exception as e:
            print(f"[cleanup] Error: {e}", flush=True)

        shutdown_event.wait(CLEANUP_INTERVAL)


def handle_shutdown(signum, frame):
    print("\nShutting down...", flush=True)
    shutdown_event.set()


def main():
    signal.signal(signal.SIGTERM, handle_shutdown)
    signal.signal(signal.SIGINT, handle_shutdown)

    config = load_config()
    stations = config.get("stations", {})

    if not stations:
        print("No stations configured. Check stations.yaml.", file=sys.stderr)
        sys.exit(1)

    os.makedirs(SEGMENTS_DIR, exist_ok=True)

    threads = []

    # Start cleanup thread
    cleanup_thread = threading.Thread(target=cleanup_old_segments, daemon=True)
    cleanup_thread.start()

    # Start one capture thread per station
    for station_id, info in stations.items():
        url = info["url"]
        print(f"Configured: {station_id} -> {info.get('name', station_id)}", flush=True)
        t = threading.Thread(target=capture_station, args=(station_id, url), daemon=True)
        t.start()
        threads.append(t)

    print(f"\nCapturing {len(stations)} stations. Segments in {SEGMENTS_DIR}/", flush=True)
    print(f"Retention: {RETENTION_SECONDS / 3600:.1f} hours", flush=True)

    # Wait for shutdown signal
    try:
        while not shutdown_event.is_set():
            shutdown_event.wait(1)
    except KeyboardInterrupt:
        shutdown_event.set()

    print("Capture stopped.", flush=True)


if __name__ == "__main__":
    main()
