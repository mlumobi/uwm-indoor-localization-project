"""Run the computer-side uplink TDoA collector, solver and floor map."""

import argparse
import csv
import json
import math
import random
import tempfile
import threading
import time
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, build_opener

from tdoa_solver import Layout, METERS_PER_TICK, TICK_HZ, TICK_MODULUS, Tracker, parse_event
from tdoa_zones import DangerZones


HERE = Path(__file__).resolve().parent
SERIAL_PREFIX = b"TDOA "
MAX_FRAME_BYTES = 4096
POSITION_COLUMNS = ("solved_at_utc", "tag_id", "tag_boot", "sequence", "x_m", "y_m", "residual_m",
                    "anchor_ids", "raw_x_m", "raw_y_m")
TIMING_COLUMNS = ("processed_at_utc", "tag_id", "tag_boot", "sequence", "anchor_id", "reference_anchor_id", "delta_ns")
ENTRY_COLUMNS = ("detected_at_utc", "tag_id", "zone_id", "zone_name", "x_m", "y_m")


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def gateway_url(value):
    if not isinstance(value, str):
        raise ValueError("Enter the main anchor's base URL.")
    value = value.strip().rstrip("/")
    address = urlsplit(value)
    if (address.scheme not in ("http", "https") or not address.hostname or address.username is not None or
            address.query or address.fragment or any(c.isspace() for c in value)):
        raise ValueError("Enter the main anchor's base URL, such as http://192.168.4.1.")
    _ = address.port
    return value


class Recording:
    def __init__(self, directory, layout):
        self.directory = directory.resolve()
        self.layout = layout
        self.path = None
        self.raw = self.positions = self.timing = self.zone_entries = None
        self.event_count = self.fix_count = 0
        self.error = ""

    def start(self):
        if self.raw is not None:
            return
        self.error = ""
        try:
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            path = self.directory / f"tdoa-{stamp}"
            path.mkdir(parents=True)
            self.path, self.event_count, self.fix_count = path, 0, 0
            (path / "layout.json").write_text(json.dumps(self.layout.as_json(), indent=2) + "\n", encoding="utf-8")
            self.positions = (path / "positions.csv").open("x", encoding="utf-8", newline="", buffering=1)
            csv.writer(self.positions).writerow(POSITION_COLUMNS)
            self.timing = (path / "timing.csv").open("x", encoding="utf-8", newline="", buffering=1)
            csv.writer(self.timing).writerow(TIMING_COLUMNS)
            self.zone_entries = (path / "zone-entries.csv").open("x", encoding="utf-8", newline="", buffering=1)
            csv.writer(self.zone_entries).writerow(ENTRY_COLUMNS)
            self.raw = (path / "events.jsonl").open("x", encoding="utf-8", buffering=1)
            self.started_at = time.monotonic()
        except OSError as error:
            self.error = str(error)
            self.stop()

    def stop(self):
        for handle in (self.raw, self.positions, self.timing, self.zone_entries):
            if handle is not None:
                try:
                    handle.close()
                except OSError as error:
                    self.error = str(error)
        self.raw = self.positions = self.timing = self.zone_entries = None

    def event(self, event, now):
        if self.raw is not None:
            try:
                self.raw.write(json.dumps({"elapsed_s": now - self.started_at, "event": event}) + "\n")
                self.event_count += 1
            except OSError as error:
                self.error = str(error)
                self.stop()

    def results(self, fixes, timing, entries):
        if self.raw is None:
            return
        try:
            writer = csv.writer(self.positions)
            for fix in fixes:
                if fix["at"] >= self.started_at:
                    writer.writerow((utc_now(), fix["tag"], fix["tag_boot"], fix["seq"], round(fix["x"], 4),
                                     round(fix["y"], 4), round(fix["rms"], 4), " ".join(map(str, fix["anchors"])),
                                     round(fix["raw_x"], 4), round(fix["raw_y"], 4)))
                    self.fix_count += 1
            writer = csv.writer(self.timing)
            for tag, boot, sequence, arrived, aligned in timing:
                if arrived < self.started_at:
                    continue
                reference = self.layout.main if self.layout.main in aligned else min(aligned)
                processed = utc_now()
                for anchor, ticks in sorted(aligned.items()):
                    if anchor != reference:
                        delta_ns = (ticks - aligned[reference]) / TICK_HZ * 1e9
                        writer.writerow((processed, tag, boot, sequence, anchor, reference, round(delta_ns, 6)))
            writer = csv.writer(self.zone_entries)
            for event in entries:
                writer.writerow((event["at"], event["tag"], event["zone_id"], event["zone_name"],
                                 round(event["x"], 4), round(event["y"], 4)))
        except OSError as error:
            self.error = str(error)
            self.stop()

    def status(self):
        return {"active": self.raw is not None, "path": str(self.path) if self.path else None,
                "directory": str(self.directory), "events": self.event_count, "fixes": self.fix_count, "error": self.error}


class Collector:
    def __init__(self, args, layout, layout_path):
        self.args = args
        self.layout = layout
        self.layout_path = layout_path
        self.layout_version = 0
        self.anchor_url = args.anchor_url
        self.tracker = Tracker(layout)
        self.recording = Recording(args.log_dir, layout)
        self.mode = "simulation" if args.simulate else "replay" if args.replay else "live"
        self.danger = DangerZones(args.log_dir.resolve(), layout, self.mode)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.source, self.status = ("Simulation" if args.simulate else "Replay" if args.replay else
                                    "Anchor USB" if args.port else "Anchor Wi-Fi"), "Starting"
        self.invalid = 0
        self.last_event = None
        self.sync_context = deque(maxlen=8)

    def set_status(self, status):
        with self.lock:
            self.status = status

    def ingest(self, value, version=None):
        try:
            event = parse_event(value)
        except (KeyError, TypeError, ValueError):
            with self.lock:
                self.invalid += 1
            return
        with self.lock:
            if version is not None and version != self.layout_version:
                return
            now = time.monotonic()
            self.last_event = now
            if self.tracker.boot != event["gateway_boot"]:
                self.sync_context.clear()
            if self.tracker.submit(event, now):
                if event["type"] == "sync":
                    self.sync_context.append((now, event))
                self.recording.event(event, now)
            self.process_fixes(now)

    def process_fixes(self, now):
        fixes, timing = self.tracker.update(now)
        # Evaluate zone entry on the accepted measurement so display smoothing adds no alarm delay.
        alarm_fixes = ({**fix, "x": fix["raw_x"], "y": fix["raw_y"]} for fix in fixes)
        entries = self.danger.observe(alarm_fixes, now, utc_now)
        self.recording.results(fixes, timing, entries)

    def snapshot(self):
        with self.lock:
            now = time.monotonic()
            self.process_fixes(now)
            return {**self.tracker.snapshot(now), "source": self.source, "status": self.status,
                    "event_age": None if self.last_event is None else now - self.last_event,
                    "invalid": self.invalid, "layout": self.layout.as_json(), "anchor_url": self.anchor_url,
                    "recording": self.recording.status(),
                    **self.danger.snapshot()}

    def set_layout(self, data):
        if self.args.replay:
            raise ValueError("Replay uses the layout captured in its recording.")
        try:
            layout = Layout.parse(data)
        except (KeyError, TypeError, AttributeError, OverflowError) as error:
            raise ValueError("Check the map bounds, fixed tag height, and anchor coordinates.") from error
        if not 2 <= len(layout.anchors) <= 8:
            raise ValueError("Enter the main anchor and one to seven side anchors.")
        url = gateway_url(data.get("anchor_url", "")) if self.anchor_url else None
        with self.lock:
            if self.recording.raw is not None:
                raise ValueError("End the current recording before changing the layout or connection.")
            changed = layout != self.layout
            geometry_changed = layout.geometry_json() != self.layout.geometry_json()
            danger = DangerZones(self.args.log_dir.resolve(), layout, self.mode) if geometry_changed else self.danger
            temporary = None
            try:
                self.layout_path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.layout_path.parent,
                                                 delete=False) as file:
                    temporary = Path(file.name)
                    saved = layout.as_json()
                    if url:
                        saved["anchor_url"] = url
                    json.dump(saved, file, indent=2)
                    file.write("\n")
                temporary.replace(self.layout_path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            if changed or url != self.anchor_url:
                # History belongs to the mode, even when the surveyed geometry changes.
                danger.entries, danger.event_id, danger.epoch = self.danger.entries, self.danger.event_id, self.danger.epoch
                danger.alarm_error = self.danger.alarm_error or danger.alarm_error
                danger.inside.clear()
                self.layout, self.anchor_url, self.danger = layout, url, danger
                self.layout_version += 1
                self.tracker = Tracker(layout)
                self.recording.layout = layout
                self.last_event = None
                self.sync_context.clear()
                if url:
                    self.status = f"Connecting to {url}"
            return {"ok": True}

    def edit_zone(self, action, identifier, data):
        with self.lock:
            if action == "create":
                self.danger.create(data)
            elif action == "rename":
                self.danger.rename(identifier, data.get("name"))
            else:
                self.danger.delete(identifier)
            return self.danger.snapshot()

    def set_recording(self, active):
        with self.lock:
            if active and self.recording.raw is None:
                self.recording.start()
                if self.recording.raw is not None:
                    for received, event in self.sync_context:
                        if self.recording.started_at - received < 2:
                            self.recording.event(event, self.recording.started_at)
            elif not active:
                self.recording.stop()
            return self.recording.status()

    def run(self):
        try:
            if self.args.simulate:
                self.simulate()
            elif self.args.replay:
                self.replay()
            elif self.args.port:
                self.read_serial()
            else:
                self.read_wifi()
        except (ImportError, OSError, KeyError, TypeError, ValueError) as error:
            self.set_status(str(error))

    def read_serial(self):
        import serial

        while not self.stop.is_set():
            try:
                with serial.Serial(baudrate=self.args.baud, timeout=0.3) as port:
                    port.port = self.args.port
                    port.dtr = port.rts = False
                    port.open()
                    self.set_status(f"Listening on {port.port}")
                    pending = b""
                    discarding = False
                    while not self.stop.is_set():
                        chunk = port.read_until(size=MAX_FRAME_BYTES)
                        if discarding:
                            discarding = not chunk.endswith(b"\n")
                            continue
                        pending += chunk
                        if pending.endswith(b"\n"):
                            if pending.startswith(SERIAL_PREFIX) and len(pending) <= MAX_FRAME_BYTES:
                                try:
                                    self.ingest(json.loads(pending[len(SERIAL_PREFIX):]))
                                except ValueError:
                                    self.ingest(None)
                            pending = b""
                        elif len(pending) >= MAX_FRAME_BYTES:
                            pending = b""
                            discarding = True
            except OSError as error:
                self.set_status(str(error))
                self.stop.wait(1.5)

    def read_wifi(self):
        opener = build_opener(ProxyHandler({}))
        boot, cursor = None, 0
        previous_version = None
        while not self.stop.is_set():
            with self.lock:
                url, version, main = self.anchor_url, self.layout_version, self.layout.main
            if version != previous_version:
                boot, cursor, previous_version = None, 0, version
            try:
                query = urlencode({"after": cursor, **({"boot": boot} if boot is not None else {})})
                with opener.open(f"{url}/api/tdoa/events?{query}", timeout=1.5) as response:
                    data = json.loads(response.read(262145))
                new_boot, last, events = data["gateway_boot"], data["cursor"], data["events"]
                if (data["v"] != 1 or type(new_boot) is not int or not 0 <= new_boot < 1 << 32 or
                        type(last) is not int or not (cursor if boot == new_boot else 0) <= last < 1 << 32 or
                        not isinstance(events, list) or len(events) > 64 or
                        any(event.get("gateway_boot") != new_boot for event in events)):
                    raise ValueError("Unsupported gateway event page")
                actual_main = data.get("main_anchor_id", main)
                if actual_main != main:
                    raise ValueError(f"Gateway is node {actual_main}. Set the main anchor ID to match.")
                with self.lock:
                    if version != self.layout_version:
                        continue
                    boot, cursor = new_boot, last
                    self.status = f"Connected to {url}"
                for event in events:
                    self.ingest(event, version)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
                with self.lock:
                    if version == self.layout_version:
                        self.status = f"Waiting for TDoA gateway · {error}"
            self.stop.wait(0.25)

    def replay(self):
        self.set_status(f"Playing {self.args.replay.name}")
        started = time.monotonic()
        last = 0.0
        with self.args.replay.open(encoding="utf-8") as file:
            for line in file:
                if not line.strip():
                    continue
                entry = json.loads(line)
                elapsed = float(entry["elapsed_s"])
                if not math.isfinite(elapsed) or elapsed < last:
                    raise ValueError("Replay timestamps must be finite and nondecreasing")
                last = elapsed
                if self.stop.wait(max(0, started + elapsed - time.monotonic())):
                    return
                self.ingest(entry["event"])
        self.set_status("Replay complete")

    def simulate(self):
        self.set_status("Generating UWB timestamps for two simulated tags")
        while not self.stop.is_set():
            with self.lock:
                layout, version = self.layout, self.layout_version
            self.simulate_layout(layout, version)

    def simulate_layout(self, layout, version):
        rng = random.Random(42)
        x0, y0, x1, y1 = layout.bounds
        main = layout.anchors[layout.main]
        gw_boot = 1234
        start_ticks = TICK_MODULUS - round(2 * TICK_HZ)
        clocks = {anchor: (gw_boot + index, rng.uniform(-25e-6, 25e-6), rng.randrange(TICK_MODULUS))
                  for index, anchor in enumerate(layout.anchors, 1)}

        def report(anchor, tick, jitter=0):
            boot, drift, offset = clocks[anchor]
            if anchor == layout.main:
                boot, drift, offset = gw_boot, 0, 0
            local = start_ticks + round(tick * (1 + drift) + jitter) + offset
            return {"anchor": anchor, "boot": boot, "ticks": local % TICK_MODULUS}

        started = time.monotonic()
        frame = 0
        while not self.stop.wait(max(0, started + frame * 0.2 - time.monotonic())):
            with self.lock:
                if version != self.layout_version:
                    return
            tick = frame * 0.2 * TICK_HZ
            arrivals = [report(anchor, tick + math.dist(point, main) / METERS_PER_TICK, rng.gauss(0, 2))
                        for anchor, point in layout.anchors.items() if anchor != layout.main]
            self.ingest({"v": 1, "type": "sync", "gateway_boot": gw_boot, "seq": frame,
                         "tx_ticks": (start_ticks + round(tick)) % TICK_MODULUS, "rx": arrivals}, version)
            for index, tag in enumerate((2001, 2002)):
                if self.stop.wait(max(0, started + frame * 0.2 + 0.05 * (index + 1) - time.monotonic())):
                    return
                phase = frame * 0.04 + index * 2.4
                position = (x0 + (x1 - x0) * (0.5 + 0.3 * math.cos(phase)),
                            y0 + (y1 - y0) * (0.5 + 0.3 * math.sin(phase)), layout.height)
                sent = tick + (index + 1) * 0.05 * TICK_HZ
                arrivals = [report(anchor, sent + math.dist(point, position) / METERS_PER_TICK
                                   + layout.timing_offsets_ns.get(anchor, 0) * 1e-9 * TICK_HZ, rng.gauss(0, 4))
                            for anchor, point in layout.anchors.items()]
                self.ingest({"v": 1, "type": "blink", "gateway_boot": gw_boot, "seq": frame,
                             "tag": tag, "tag_boot": tag, "rx": arrivals}, version)
            frame += 1


def run(args, layout, layout_path):
    collector = Collector(args, layout, layout_path)
    page = (HERE / "tdoa_dashboard.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def reply(self, data, content_type="application/json", status=200):
            content = data if isinstance(data, bytes) else json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            if self.path == "/":
                self.reply(page, "text/html; charset=utf-8")
            elif self.path == "/api/tdoa":
                self.reply(collector.snapshot())
            else:
                self.send_error(404)

        def do_POST(self):
            if self.headers.get("Content-Type") != "application/json":
                self.send_error(415)
                return
            if self.path in ("/api/tdoa/record/start", "/api/tdoa/record/stop"):
                self.reply(collector.set_recording(self.path.endswith("/start")))
                return
            parts = self.path.split("/")
            if self.path == "/api/tdoa/settings":
                action, identifier = "settings", None
            elif self.path == "/api/tdoa/zones":
                action, identifier = "create", None
            elif len(parts) == 6 and parts[:4] == ["", "api", "tdoa", "zones"] and parts[5] in ("rename", "delete"):
                identifier, action = parts[4:]
            else:
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    raise ValueError("Invalid data size.")
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict) or (action == "create" and not {"name", "vertices"} <= data.keys()):
                    raise ValueError("Invalid data.")
                self.reply(collector.set_layout(data) if action == "settings" else collector.edit_zone(action, identifier, data))
            except ValueError as error:
                self.reply({"error": str(error)}, status=400)
            except KeyError:
                self.reply({"error": "This danger zone no longer exists."}, status=404)
            except OSError as error:
                self.reply({"error": f"Could not save changes. {error}"}, status=500)

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", args.http_port), Handler) as server:
        threading.Thread(target=collector.run, daemon=True).start()
        print(f"TDoA dashboard running at http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            collector.stop.set()
            collector.set_recording(False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--simulate", action="store_true", help="Generate simulated UWB timestamp events.")
    source.add_argument("--replay", type=Path, help="Play a recording's events.jsonl.")
    source.add_argument("--port", help="Main anchor's serial port, such as COM4 or /dev/cu.usbmodem123.")
    source.add_argument("--anchor-url", help="Main anchor's Wi-Fi URL, such as http://192.168.4.1.")
    parser.add_argument("--layout", type=Path, help="Use this surveyed layout JSON and save dashboard edits to it.")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--http-port", type=int, default=8767)
    parser.add_argument("--log-dir", type=Path, default=HERE / "logs")
    args = parser.parse_args()
    mode = "simulation" if args.simulate else "live"
    layout_path = args.layout or (args.replay.with_name("layout.json") if args.replay else
                                  args.log_dir / f"tdoa-layout-{mode}.json")
    try:
        if args.layout or args.replay or layout_path.exists():
            data = json.loads(layout_path.read_text(encoding="utf-8"))
        elif args.simulate:
            data = json.loads((HERE / "tdoa_layout.json").read_text(encoding="utf-8"))
        else:
            data = {"bounds_m": [0, 0, 8, 6], "tag_height_m": 0.8, "main_anchor_id": 1003,
                    "anchors": {"1003": [0, 0, 2.1]}}
        config = Layout.parse(data)
        if not (args.simulate or args.replay or args.port):
            args.anchor_url = gateway_url(args.anchor_url or data.get("anchor_url", "http://192.168.4.1"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(f"Cannot load {layout_path} · {error}")
    run(args, config, layout_path)


if __name__ == "__main__":
    main()
