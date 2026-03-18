#!/usr/bin/env python3
"""
server.py - Serves time-delayed HLS streams.

For each station, generates an HLS playlist pointing to segments
from 7 hours ago. Players poll the playlist URL to get a continuous
delayed stream.

Usage:
    http://<host>:8080/bbc_radio_one/stream.m3u8
    http://<host>:8080/bbc_radio_one/1742302800.ts
    http://<host>:8080/                              (station list)
"""

import os
import time
import json
import yaml
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn

SEGMENTS_DIR = "/tmp/streams"
CONFIG_PATH = "/opt/delayed-radio/stations.yaml"
DELAY_SECONDS = 7 * 3600  # 7 hours
SEGMENT_DURATION = 10  # seconds
WINDOW_SIZE = 6  # segments in each playlist (60 seconds of audio)
PORT = 8080


def load_config():
    with open(CONFIG_PATH, "r") as f:
        return yaml.safe_load(f)


CONFIG = load_config()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        # Quieter logging - just method and path
        print(f"{self.address_string()} {args[0]}", flush=True)

    def do_GET(self):
        path = self.path.strip("/").split("?")[0]

        # Root: list available stations
        if path == "":
            self.serve_index()
            return

        parts = path.split("/")

        # /<station>/stream.m3u8
        if len(parts) == 2 and parts[1] == "stream.m3u8":
            self.serve_playlist(parts[0])
            return

        # /<station>/<timestamp>.ts
        if len(parts) == 2 and parts[1].endswith(".ts"):
            self.serve_segment(parts[0], parts[1])
            return

        self.send_error(404)

    def serve_index(self):
        """List all stations and their stream URLs."""
        stations = CONFIG.get("stations", {})
        lines = ["Delayed Radio - Available Stations", "=" * 40, ""]
        for station_id, info in stations.items():
            name = info.get("name", station_id)
            lines.append(f"{name}")
            lines.append(f"  /{station_id}/stream.m3u8")

            # Show buffer status
            station_dir = os.path.join(SEGMENTS_DIR, station_id)
            if os.path.isdir(station_dir):
                segments = self._get_segment_timestamps(station_dir)
                if segments:
                    buffered = (segments[-1] - segments[0]) / 3600
                    lines.append(f"  Buffered: {buffered:.1f} hours ({len(segments)} segments)")
                    if buffered >= (DELAY_SECONDS / 3600):
                        lines.append("  Status: READY")
                    else:
                        needed = (DELAY_SECONDS / 3600) - buffered
                        lines.append(f"  Status: BUFFERING ({needed:.1f}h remaining)")
                else:
                    lines.append("  Status: NO DATA")
            else:
                lines.append("  Status: NOT CAPTURING")
            lines.append("")

        body = "\n".join(lines)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body.encode())

    def serve_playlist(self, station_id):
        """Generate an HLS playlist from segments that are 7 hours old."""
        station_dir = os.path.join(SEGMENTS_DIR, station_id)

        if station_id not in CONFIG.get("stations", {}):
            self.send_error(404, "Unknown station")
            return

        if not os.path.isdir(station_dir):
            self.send_error(503, "Station not yet capturing")
            return

        segments = self._get_segment_timestamps(station_dir)

        if not segments:
            self.send_error(503, "No segments available")
            return

        now = int(time.time())
        target = now - DELAY_SECONDS

        # Find all segments at or before the target time
        available = [ts for ts in segments if ts <= target]

        if len(available) < WINDOW_SIZE:
            buffered = (segments[-1] - segments[0]) / 3600 if len(segments) > 1 else 0
            remaining = (DELAY_SECONDS / 3600) - buffered
            self.send_response(503)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Retry-After", "60")
            self.end_headers()
            msg = f"Buffering: {buffered:.1f}h captured, need {DELAY_SECONDS / 3600:.0f}h. ~{remaining:.1f}h remaining."
            self.wfile.write(msg.encode())
            return

        # Take the most recent WINDOW_SIZE segments from the delayed window
        window = available[-WINDOW_SIZE:]

        # Media sequence: use the first segment's timestamp divided by
        # segment duration for a stable, monotonically increasing value
        media_sequence = window[0] // SEGMENT_DURATION

        playlist = "#EXTM3U\n"
        playlist += "#EXT-X-VERSION:3\n"
        playlist += f"#EXT-X-TARGETDURATION:{SEGMENT_DURATION}\n"
        playlist += f"#EXT-X-MEDIA-SEQUENCE:{media_sequence}\n"
        playlist += "\n"

        for ts in window:
            playlist += f"#EXTINF:{SEGMENT_DURATION}.0,\n"
            playlist += f"/{station_id}/{ts}.ts\n"

        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.apple.mpegurl")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(playlist.encode())

    def serve_segment(self, station_id, filename):
        """Serve an individual .ts segment file."""
        filepath = os.path.join(SEGMENTS_DIR, station_id, filename)

        # Prevent path traversal
        if ".." in filename or "/" in filename:
            self.send_error(403)
            return

        if not os.path.isfile(filepath):
            self.send_error(404, "Segment not found")
            return

        try:
            with open(filepath, "rb") as f:
                data = f.read()
        except OSError:
            self.send_error(500)
            return

        self.send_response(200)
        self.send_header("Content-Type", "video/mp2t")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public, max-age=3600")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def _get_segment_timestamps(self, station_dir):
        """Get sorted list of segment timestamps from a station directory."""
        timestamps = []
        try:
            for f in os.listdir(station_dir):
                if f.endswith(".ts"):
                    try:
                        timestamps.append(int(f[:-3]))
                    except ValueError:
                        continue
        except OSError:
            pass
        timestamps.sort()
        return timestamps


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    """Handle each request in a new thread."""
    daemon_threads = True


def main():
    server = ThreadedHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Delayed Radio server listening on port {PORT}", flush=True)
    print(f"Delay: {DELAY_SECONDS // 3600} hours", flush=True)
    print(f"Segments dir: {SEGMENTS_DIR}", flush=True)
    print(f"Stations:", flush=True)
    for sid, info in CONFIG.get("stations", {}).items():
        print(f"  http://0.0.0.0:{PORT}/{sid}/stream.m3u8 - {info.get('name', sid)}", flush=True)
    print(flush=True)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.", flush=True)
        server.shutdown()


if __name__ == "__main__":
    main()
