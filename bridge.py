#!/usr/bin/env python3
"""
Govee LAN Bridge — HTTP <-> Govee LAN (UDP) translator with a dynamic scene engine.

Deployed as a Docker container (see docker-compose.yml) on a Linux host
on the same LAN/subnet as your Govee lights. For development, running
from source also works:

    pip install -r requirements.txt
    python3 bridge.py

Then open http://<this-machine-ip>:8055/ in a browser.

LAN control must be enabled per-device in the Govee Home app
(Device Settings -> LAN Control).
"""

import atexit
import base64
import datetime
import json
import os
import socket
import struct
import threading
import time
import math
import random
import uuid
import urllib.error
import urllib.parse
import urllib.request
from flask import Flask, request, jsonify, redirect, send_from_directory

# Music sync (design §4, §5, §7, §9): Music Assistant client, beat
# clock, music sync engine, presets. These modules degrade gracefully
# when their optional deps (websocket-client, aubio) are missing, so
# the bridge still runs without them.
from ma_client import MusicAssistantClient
from audio.beatclock import BeatClock
from music_sync import (MusicSyncEngine, PATTERNS, SYNC_PALETTES,
                        ALL_PALETTES, palette_hex, resolve_palette)
from audio.live_tap import LiveAudioTap, load_tap_config
from auto_choreo import (AutoChoreographer, build_plan, plan_for_track,
                         FALLBACK_BPM)
from presets import PresetsStore

# Sprint 2 (Choreography): sequences, shows, transitions and the
# pattern library are core modules — a missing one must fail loudly
# at startup, never silently degrade.
from sequences import SequencesStore
from sequence_engine import SequenceEngine
from transitions import Crossfade
from shows import ShowsStore, ShowRunner
from plexamp import PlexampClient
from emergency import emergency_stop_all
from patterns import PATTERN_DEFS, NEW_PATTERNS as NEW_SCENE_PATTERNS

# Sprint 3 (automation & scheduling): the show scheduler and the
# attract / show / off state machine. Core modules, same rule as
# Sprint 2 — a missing one must fail loudly at startup.
from scheduler import ScheduleStore, Scheduler, get_tzinfo
from show_state import ShowStateMachine

# Sprint 4 (layout / preview / custom scenes): pure modules — a
# missing one must fail loudly at startup, never silently degrade.
from layout import LayoutStore, zones_with_regions
from preview import Previewer
from custom_scenes import (CustomScenesStore, as_scene,
                           public as custom_scene_public)
from version import VERSION
# Sprint 5 (sequence sharing): import a sequence from a URL. Pure
# module — a missing one must fail loudly at startup, never
# silently degrade.
from sequence_sharing import import_sequence_from_url
# Per-light control for multi-light fixtures (ground lights, spotlight
# kits, permanent lights). Opt-in per device; see segments.py.
import segments as seg


# Paths are plain source-tree paths: the app runs from source inside
# its Docker container (see Dockerfile), and from source when run
# directly for development.
APP_HOME = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(APP_HOME, "static")
DOCS_DIR = os.path.join(APP_HOME, "docs", "site")

# ----------------------------------------------------------------------------
# Govee LAN protocol
# ----------------------------------------------------------------------------

MULTICAST_GROUP = "239.255.255.250"
MULTICAST_PORT = 4001
DEVICE_PORT = 4003
SCAN_MSG = {"msg": {"cmd": "scan", "data": {"account_topic": "reserve"}}}


def udp_send(ip, payload, timeout=1.0, wait_reply=True):
    """Send a JSON command to a device over UDP and return any reply.

    ``wait_reply=False`` is fire-and-forget: the datagram is sent
    and the call returns immediately without waiting for a reply.
    Use it on the emergency-stop path, where waiting out a reply
    timeout per light would blow the stop's time budget when a
    device is unreachable. Every other caller keeps the default
    and waits for its reply exactly as before.
    """
    data = json.dumps(payload).encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(data, (ip, DEVICE_PORT))
        if not wait_reply:
            return None
        try:
            resp, _ = sock.recvfrom(4096)
            return json.loads(resp.decode("utf-8", errors="ignore"))
        except socket.timeout:
            return None
    finally:
        sock.close()


def cmd_turn(value):
    return {"msg": {"cmd": "turn", "data": {"value": 1 if value else 0}}}


def cmd_brightness(value):
    v = max(1, min(100, int(value)))
    return {"msg": {"cmd": "brightness", "data": {"value": v}}}


def cmd_color(r, g, b):
    return {
        "msg": {
            "cmd": "colorwc",
            "data": {
                "color": {
                    "r": max(0, min(255, int(r))),
                    "g": max(0, min(255, int(g))),
                    "b": max(0, min(255, int(b))),
                },
                "colorTemInKelvin": 0,
            },
        }
    }


def cmd_color_temp(kelvin):
    return {
        "msg": {
            "cmd": "colorwc",
            "data": {
                "color": {"r": 0, "g": 0, "b": 0},
                "colorTemInKelvin": max(2000, min(9000, int(kelvin))),
            },
        }
    }


def cmd_status():
    return {"msg": {"cmd": "devStatus", "data": {}}}


def discover(timeout=3.0):
    """Multicast scan for Govee LAN devices. Returns list of device dicts."""
    found = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.settimeout(timeout)
    # Join multicast group
    mreq = struct.pack("4sl", socket.inet_aton(MULTICAST_GROUP), socket.INADDR_ANY)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
    except OSError:
        pass
    try:
        sock.sendto(json.dumps(SCAN_MSG).encode(), (MULTICAST_GROUP, MULTICAST_PORT))
    except OSError:
        return []
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            data, addr = sock.recvfrom(4096)
            try:
                msg = json.loads(data.decode("utf-8", errors="ignore"))
            except (ValueError, UnicodeDecodeError):
                continue
            inner = msg.get("msg", {})
            if inner.get("cmd") in ("scan", "devStatus"):
                d = inner.get("data", {})
                ip = d.get("ip") or addr[0]
                mac = d.get("device") or d.get("bleMac") or ip
                if mac and mac not in found:
                    found[mac] = {
                        "id": mac,
                        "ip": ip,
                        "model": d.get("sku", "unknown"),
                        "name": d.get("deviceName", d.get("sku", "Govee Light")),
                    }
        except socket.timeout:
            break
        except OSError:
            break
    sock.close()
    return list(found.values())


# ----------------------------------------------------------------------------
# Scene definitions
# ----------------------------------------------------------------------------

def _rgb(r, g, b):
    return (r, g, b)


SCENES = [
    # ---------------- Halloween ----------------
    {
        "id": "haunted-mansion",
        "name": "Haunted Mansion",
        "category": "halloween",
        "description": "Deep purple and eerie green drift like fog through a graveyard.",
        "palette": [_rgb(102, 0, 153), _rgb(20, 120, 40), _rgb(60, 0, 110), _rgb(0, 90, 60)],
        "pattern": "fade",
        "speed": 0.35,
    },
    {
        "id": "jack-o-lantern",
        "name": "Jack-o'-Lantern",
        "category": "halloween",
        "description": "Flickering candle-orange, like light spilling from a carved pumpkin.",
        "palette": [_rgb(255, 120, 0), _rgb(255, 170, 40), _rgb(230, 90, 0)],
        "pattern": "flicker",
        "speed": 1.0,
    },
    {
        "id": "witchs-brew",
        "name": "Witch's Brew",
        "category": "halloween",
        "description": "Toxic green and arcane purple swirl in the cauldron.",
        "palette": [_rgb(57, 255, 20), _rgb(140, 0, 200), _rgb(20, 200, 60), _rgb(180, 40, 220)],
        "pattern": "fade",
        "speed": 0.7,
    },
    {
        "id": "blood-moon",
        "name": "Blood Moon",
        "category": "halloween",
        "description": "A slow crimson pulse under a harvest moon.",
        "palette": [_rgb(160, 0, 0), _rgb(90, 0, 10)],
        "pattern": "pulse",
        "speed": 0.5,
    },
    {
        "id": "phantom-chase",
        "name": "Phantom Chase",
        "category": "halloween",
        "description": "Ghostly violet and sickly green trade places down the line.",
        "palette": [_rgb(120, 40, 200), _rgb(40, 160, 60), _rgb(200, 60, 180)],
        "pattern": "chase",
        "speed": 0.8,
    },
    # ---------------- Christmas ----------------
    {
        "id": "classic-christmas",
        "name": "Classic Christmas",
        "category": "christmas",
        "description": "Timeless red and green, gently trading places.",
        "palette": [_rgb(255, 20, 20), _rgb(20, 160, 40)],
        "pattern": "fade",
        "speed": 0.5,
    },
    {
        "id": "winter-wonderland",
        "name": "Winter Wonderland",
        "category": "christmas",
        "description": "Icy blue with random snow-white sparkles.",
        "palette": [_rgb(120, 180, 255), _rgb(200, 230, 255), _rgb(255, 255, 255)],
        "pattern": "sparkle",
        "speed": 0.8,
    },
    {
        "id": "candy-cane",
        "name": "Candy Cane",
        "category": "christmas",
        "description": "Peppermint red and white in a rolling chase.",
        "palette": [_rgb(255, 30, 30), _rgb(255, 255, 255)],
        "pattern": "chase",
        "speed": 1.0,
    },
    {
        "id": "northern-lights",
        "name": "Northern Lights",
        "category": "christmas",
        "description": "Aurora greens, teals and violets breathing across the sky.",
        "palette": [_rgb(20, 200, 120), _rgb(40, 160, 200), _rgb(120, 60, 200), _rgb(30, 220, 160)],
        "pattern": "fade",
        "speed": 0.4,
    },
    {
        "id": "golden-noel",
        "name": "Golden Noël",
        "category": "christmas",
        "description": "Warm gold and amber glowing like candlelight in a window.",
        "palette": [_rgb(255, 190, 60), _rgb(255, 150, 30), _rgb(255, 220, 130)],
        "pattern": "flicker",
        "speed": 0.6,
    },
    # ---------------- Everyday ----------------
    {
        "id": "sunset-glow",
        "name": "Sunset Glow",
        "category": "everyday",
        "description": "Amber to rose, the last light of the day.",
        "palette": [_rgb(255, 140, 40), _rgb(255, 80, 80), _rgb(200, 60, 120)],
        "pattern": "fade",
        "speed": 0.4,
    },
    {
        "id": "ocean-breeze",
        "name": "Ocean Breeze",
        "category": "everyday",
        "description": "Deep blue to aqua, slow and calm.",
        "palette": [_rgb(20, 60, 200), _rgb(20, 180, 200), _rgb(60, 120, 255)],
        "pattern": "fade",
        "speed": 0.4,
    },
]


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


# ----------------------------------------------------------------------------
# Scene engine — runs in a background thread so scenes survive a closed tab
# ----------------------------------------------------------------------------

class SceneEngine:
    def __init__(self, send_fn):
        self._send = send_fn          # send_fn(device_id, r, g, b)
        self._lock = threading.Lock()
        self._active = None           # scene dict
        self._speed = 1.0
        self._devices = []            # device ids in play
        self._stop = threading.Event()
        self._thread = None
        self._transition = None       # Crossfade in progress, or None
        self._last_frame = {}         # device_id -> (r, g, b) last sent

    def start(self, scene, device_ids, speed=None, transition=None):
        self.stop()
        with self._lock:
            self._active = scene
            self._speed = float(speed) if speed else float(scene.get("speed", 0.5))
            self._devices = list(device_ids)
            self._transition = transition
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self):
        with self._lock:
            self._stop.set()
            self._active = None
            self._devices = []
            self._transition = None

    @property
    def last_frame(self):
        """Copy of the last frame sent ({device_id: (r, g, b)})."""
        with self._lock:
            return dict(self._last_frame)

    def status(self):
        with self._lock:
            return {
                "active": self._active["id"] if self._active else None,
                "speed": self._speed,
                "devices": list(self._devices),
            }

    # -- animation core ------------------------------------------------------
    def _run(self):
        scene = self._active
        palette = scene["palette"]
        pattern = scene.get("pattern", "fade")
        speed = self._speed
        n = len(palette)
        t = 0.0
        # per-device phase offsets so lights feel organic, not lockstep
        with self._lock:
            devices = list(self._devices)
        phases = {d: (i / max(1, len(devices))) for i, d in enumerate(devices)}

        while not self._stop.is_set():
            with self._lock:
                devices = list(self._devices)
                transition = self._transition
            if not devices:
                break
            frame = {}
            for dev in devices:
                ph = phases.get(dev, 0.0)
                frame[dev] = self._frame(pattern, palette, n, t + ph, speed)
            if transition is not None:
                try:
                    frame = transition.blend(frame)
                except Exception:
                    pass
                if getattr(transition, "done", False):
                    with self._lock:
                        if self._transition is transition:
                            self._transition = None
            with self._lock:
                self._last_frame = dict(frame)
            for dev, color in frame.items():
                try:
                    self._send(dev, *color)
                except Exception:
                    pass
            # tick rate scales with speed; ~8 fps base
            dt = 0.12 / max(0.2, speed)
            time.sleep(dt)
            t += dt * speed

    @staticmethod
    def _frame(pattern, palette, n, t, speed):
        if pattern == "fade":
            # smooth crossfade looping through palette
            pos = (t * 0.5) % n
            i0 = int(pos) % n
            i1 = (i0 + 1) % n
            frac = pos - int(pos)
            # smoothstep easing
            frac = frac * frac * (3 - 2 * frac)
            return _lerp(palette[i0], palette[i1], frac)

        if pattern == "chase":
            # hard step through palette, each device offset by phase
            idx = int(t * 1.5) % n
            return palette[idx]

        if pattern == "flicker":
            # candle-like: mostly palette[0..1], random brightness dips
            base = palette[int(t * 0.7) % n]
            dip = random.uniform(0.55, 1.0)
            jitter = random.uniform(-14, 14)
            return tuple(max(0, min(255, int(c * dip + jitter))) for c in base)

        if pattern == "sparkle":
            # calm base color with occasional bright flashes
            base = palette[0]
            if random.random() < 0.12:
                return palette[-1]  # sparkle color (usually white)
            shimmer = random.uniform(0.85, 1.0)
            return tuple(int(c * shimmer) for c in base)

        if pattern == "pulse":
            # brightness breathing on palette[0] -> palette[1] tint shift
            s = (math.sin(t * 2.2) + 1) / 2  # 0..1
            s = s * s * (3 - 2 * s)
            col = _lerp(palette[0], palette[1], s)
            dim = 0.45 + 0.55 * s
            return tuple(int(c * dim) for c in col)

        if pattern in NEW_SCENE_PATTERNS:
            from patterns import scene_frame
            return scene_frame(pattern, palette, n, t, speed)

        # fallback: slow fade
        pos = (t * 0.5) % n
        i0 = int(pos) % n
        return _lerp(palette[i0], palette[(i0 + 1) % n], pos - int(pos))


# ----------------------------------------------------------------------------
# Per-light effects (Hue-style) — candle & fireplace flicker loops.
# Unlike scenes (one animation across many lights), an effect runs on a
# single light until something else changes that light.
# ----------------------------------------------------------------------------

EFFECTS = {
    "candle": {
        "name": "Candle",
        "description": "Soft warm flicker, like a candle in still air.",
    },
    "fireplace": {
        "name": "Fireplace",
        "description": "Deep ember reds and orange flares, like a real hearth.",
    },
}


def _effect_frame(effect, st):
    """Advance one effect's random-walk state and return an (r, g, b) frame.

    `st` is a per-device dict carried between ticks (~10 fps). Brightness is
    baked into the RGB values, the same way the scene engine's flicker works.
    """
    if "level" not in st:
        st.update({"level": 0.85, "target": 0.9, "wait": 0})

    if effect == "candle":
        # gentle: slow target changes, small swings, warm gold throughout
        if st["wait"] <= 0:
            st["target"] = random.uniform(0.72, 1.0)
            st["wait"] = random.randint(3, 18)          # 0.3–1.8 s per drift
        st["wait"] -= 1
        st["level"] += (st["target"] - st["level"]) * 0.25
        lvl = st["level"] + random.uniform(-0.03, 0.03)
        col = _lerp((255, 138, 42), (255, 208, 118), max(0.0, min(1.0, lvl)))
        return tuple(max(0, min(255, int(c * lvl))) for c in col)

    if effect == "fireplace":
        # dramatic: fast swings, ember dips, occasional bright flares
        if st["wait"] <= 0:
            r = random.random()
            if r < 0.10:
                st["target"] = 1.0                     # flare-up
            elif r < 0.20:
                st["target"] = random.uniform(0.28, 0.45)  # gust / settle
            else:
                st["target"] = random.uniform(0.5, 0.95)
            st["wait"] = random.randint(2, 8)           # 0.2–0.8 s per move
        st["wait"] -= 1
        st["level"] += (st["target"] - st["level"]) * 0.35
        lvl = max(0.15, min(1.05, st["level"] + random.uniform(-0.07, 0.07)))
        # colour follows heat: deep ember red when low, gold when flaring
        if lvl < 0.6:
            col = _lerp((176, 30, 0), (255, 120, 12), lvl / 0.6)
        else:
            col = _lerp((255, 120, 12), (255, 186, 64), (lvl - 0.6) / 0.4)
        return tuple(max(0, min(255, int(c * lvl))) for c in col)

    return (255, 255, 255)


class EffectEngine:
    """One flicker loop per device, each in its own daemon thread."""

    def __init__(self, send_fn):
        self._send = send_fn          # send_fn(device_id, r, g, b)
        self._lock = threading.Lock()
        self._running = {}            # device_id -> {"effect": name, "stop": Event}
        self._last_frame = {}         # device_id -> (r, g, b) last sent

    def start(self, device_id, effect):
        self.stop(device_id)
        stop_evt = threading.Event()
        with self._lock:
            self._running[device_id] = {"effect": effect, "stop": stop_evt}
        threading.Thread(target=self._run, args=(device_id, effect, stop_evt),
                         daemon=True).start()

    def stop(self, device_id):
        with self._lock:
            entry = self._running.pop(device_id, None)
            self._last_frame.pop(device_id, None)
        if entry:
            entry["stop"].set()

    def stop_all(self):
        with self._lock:
            entries = list(self._running.values())
            self._running.clear()
        for e in entries:
            e["stop"].set()

    def status(self):
        with self._lock:
            return {d: e["effect"] for d, e in self._running.items()}

    @property
    def last_frame(self):
        """Copy of the last frame sent ({device_id: (r, g, b)})."""
        with self._lock:
            return dict(self._last_frame)

    def _run(self, device_id, effect, stop_evt):
        st = {}
        while not stop_evt.is_set():
            color = _effect_frame(effect, st)
            with self._lock:
                self._last_frame[device_id] = color
            try:
                self._send(device_id, *color)
            except Exception:
                pass
            stop_evt.wait(0.1)        # ~10 fps


# ----------------------------------------------------------------------------
# Flask app
# ----------------------------------------------------------------------------

app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="")
devices = {}          # id -> {id, ip, model, name}
devices_lock = threading.Lock()


def send_color(device_id, r, g, b):
    with devices_lock:
        dev = devices.get(device_id)
    if not dev:
        raise KeyError(device_id)
    # Last writer wins: a whole-device colour ends any per-light run.
    segment_engine.release(device_id)
    udp_send(dev["ip"], cmd_color(r, g, b), timeout=0.5)


engine = SceneEngine(send_color)
effects = EffectEngine(send_color)


def _manual_devices_path():
    """Manual-device file, resolved from DATA_DIR at call time."""
    return os.path.join(DATA_DIR, "manual_devices.json")


def _manual_devices():
    """Manually-added devices (model 'manual'), as saved records."""
    with devices_lock:
        return [{"ip": d["ip"], "name": d.get("name", d["ip"])}
                for d in devices.values() if d.get("model") == "manual"]


def _save_manual_devices():
    """Persist manually-added devices (atomic write, same as the stores)."""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = _manual_devices_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(_manual_devices(), f, indent=2)
    os.replace(tmp, _manual_devices_path())


def _load_manual_devices():
    """Restore manually-added devices saved by _save_manual_devices.

    Each saved IP is probed (unicast, so it works across the VLANs
    multicast cannot reach) and merged into the devices dict. A light
    that is off or unreachable is still restored — it shows up
    reachable on the next probe — so a restart never drops a manual
    add. Returns the restored device dicts.
    """
    try:
        with open(_manual_devices_path()) as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return []
    if not isinstance(saved, list):
        return []
    restored = []
    for entry in saved:
        if not isinstance(entry, dict):
            continue
        ip = (entry.get("ip") or "").strip()
        if not ip:
            continue
        name = entry.get("name") or ip
        resp = udp_send(ip, cmd_status(), timeout=1.5)
        dev = {"id": ip, "ip": ip, "model": "manual", "name": name,
               "reachable": resp is not None}
        with devices_lock:
            devices[ip] = dev
        restored.append(dev)
    return restored


def refresh_devices():
    found = discover()
    with devices_lock:
        for d in found:
            devices[d["id"]] = d
    return list(devices.values())


@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")

@app.route("/guest")
def guest():
    return send_from_directory(STATIC_DIR, "guest.html")


@app.route("/docs")
@app.route("/docs/<path:page>")
def docs(page="index.html"):
    """Serve the static docs site (docs/site/) — no build step, no
    dependency. Only .html files inside DOCS_DIR are served; anything
    else (including traversal) is a 404. A missing file 404s via
    send_from_directory, same as / and /guest."""
    if not page:
        page = "index.html"
    if not page.endswith(".html") or "/" in page or ".." in page:
        return jsonify({"error": "not found"}), 404
    return send_from_directory(DOCS_DIR, page)



@app.route("/api/devices", methods=["GET"])
def api_devices():
    with devices_lock:
        devs = list(devices.values())
    out = []
    for d in devs:
        r, z = _spaces_for(d["id"])
        dd = dict(d)
        dd["rooms"] = r
        dd["zones"] = z
        dd["segments"] = segment_store.get(d["id"])
        dd["segment_hint"] = seg.model_hint(d.get("model"))
        out.append(dd)
    return jsonify(out)


@app.route("/api/devices/rescan", methods=["POST"])
def api_rescan():
    return jsonify(refresh_devices())


@app.route("/api/devices/add", methods=["POST"])
def api_add_manual():
    """Manually add a device by IP (for subnets multicast can't reach)."""
    body = request.get_json(force=True)
    ip = body.get("ip", "").strip()
    name = body.get("name", ip) or ip
    if not ip:
        return jsonify({"error": "ip required"}), 400
    # probe it
    resp = udp_send(ip, cmd_status(), timeout=1.5)
    dev_id = ip
    with devices_lock:
        devices[dev_id] = {"id": dev_id, "ip": ip,
                           "model": "manual", "name": name,
                           "reachable": resp is not None}
    _save_manual_devices()
    return jsonify(devices[dev_id])


@app.route("/api/devices/<dev_id>/effect", methods=["POST"])
def api_effect(dev_id):
    """Start or stop a per-light effect. Body: {"effect": "candle"|"fireplace"|null}"""
    body = request.get_json(force=True)
    effect = body.get("effect")
    with devices_lock:
        dev = devices.get(dev_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    if effect in EFFECTS:
        engine.stop()                 # scenes and effects never share the lights
        music_sync.stop()
        auto_choreographer.stop()
        sequence_engine.stop()
        show_runner.stop()
        segment_engine.release(dev_id)
        udp_send(dev["ip"], cmd_turn(1), timeout=0.8)
        effects.start(dev_id, effect)
        return jsonify({"ok": True, "effect": effect})
    effects.stop(dev_id)
    return jsonify({"ok": True, "effect": None})


@app.route("/api/devices/<dev_id>/power", methods=["POST"])
def api_power(dev_id):
    segment_engine.release(dev_id)
    engine.stop()
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    effects.stop(dev_id)
    body = request.get_json(force=True)
    on = bool(body.get("on", True))
    with devices_lock:
        dev = devices.get(dev_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    udp_send(dev["ip"], cmd_turn(on), timeout=0.8)
    return jsonify({"ok": True, "on": on})


@app.route("/api/devices/<dev_id>/brightness", methods=["POST"])
def api_brightness(dev_id):
    sequence_engine.stop()
    show_runner.stop()
    body = request.get_json(force=True)
    with devices_lock:
        dev = devices.get(dev_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    udp_send(dev["ip"], cmd_brightness(body.get("value", 100)), timeout=0.8)
    return jsonify({"ok": True})


@app.route("/api/devices/<dev_id>/color", methods=["POST"])
def api_color(dev_id):
    segment_engine.release(dev_id)
    engine.stop()
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    effects.stop(dev_id)
    body = request.get_json(force=True)
    with devices_lock:
        dev = devices.get(dev_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    r, g, b = int(body.get("r", 255)), int(body.get("g", 255)), int(body.get("b", 255))
    udp_send(dev["ip"], cmd_color(r, g, b), timeout=0.8)
    return jsonify({"ok": True})


@app.route("/api/devices/<dev_id>/color-temp", methods=["POST"])
def api_color_temp(dev_id):
    segment_engine.release(dev_id)
    engine.stop()
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    effects.stop(dev_id)
    body = request.get_json(force=True)
    with devices_lock:
        dev = devices.get(dev_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    udp_send(dev["ip"], cmd_color_temp(body.get("kelvin", 4000)), timeout=0.8)
    return jsonify({"ok": True})


@app.route("/api/scenes", methods=["GET"])
def api_scenes():
    out = []
    for s in SCENES:
        out.append({
            "id": s["id"], "name": s["name"], "category": s["category"],
            "description": s["description"],
            "palette": ["#%02x%02x%02x" % c for c in s["palette"]],
            "pattern": s["pattern"], "speed": s["speed"],
        })
    for custom in custom_scenes_store.list():
        out.append(custom_scene_public(custom))
    return jsonify(out)
def api_scenes():
    out = []
    for s in SCENES:
        out.append({
            "id": s["id"], "name": s["name"], "category": s["category"],
            "description": s["description"],
            "palette": ["#%02x%02x%02x" % c for c in s["palette"]],
            "pattern": s["pattern"], "speed": s["speed"],
        })
    return jsonify(out)


@app.route("/api/scenes/start", methods=["POST"])
def api_scene_start():
    body = request.get_json(force=True)
    scene_id = body.get("scene")
    scene = next((s for s in SCENES if s["id"] == scene_id), None)
    if scene is None:
        custom = custom_scenes_store.get(scene_id)
        if custom is not None:
            scene = as_scene(custom)
    if not scene:
        return jsonify({"error": "unknown scene"}), 404
    transition, err = _parse_transition(body)
    if err:
        return jsonify({"error": err}), 400
    with devices_lock:
        dev_ids = body.get("devices") or list(devices.keys())
    effects.stop_all()                # scenes take over from any running effects
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    # turn everything on first so the scene is visible
    for d in dev_ids:
        with devices_lock:
            dev = devices.get(d)
        if dev:
            udp_send(dev["ip"], cmd_turn(1), timeout=0.5)
    engine.start(scene, dev_ids, body.get("speed"), transition=transition)
    return jsonify({"ok": True, "scene": scene_id})
def api_scene_start():
    body = request.get_json(force=True)
    scene_id = body.get("scene")
    scene = next((s for s in SCENES if s["id"] == scene_id), None)
    if not scene:
        return jsonify({"error": "unknown scene"}), 404
    transition, err = _parse_transition(body)
    if err:
        return jsonify({"error": err}), 400
    with devices_lock:
        dev_ids = body.get("devices") or list(devices.keys())
    effects.stop_all()                # scenes take over from any running effects
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    # turn everything on first so the scene is visible
    for d in dev_ids:
        with devices_lock:
            dev = devices.get(d)
        if dev:
            udp_send(dev["ip"], cmd_turn(1), timeout=0.5)
    engine.start(scene, dev_ids, body.get("speed"), transition=transition)
    return jsonify({"ok": True, "scene": scene_id})


@app.route("/api/scenes/stop", methods=["POST"])
def api_scene_stop():
    engine.stop()
    _note_show_stopped()
    return jsonify({"ok": True})


@app.route("/api/scenes", methods=["POST"])
def api_scenes_create():
    scene, err = custom_scenes_store.create(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(custom_scene_public(scene)), 201


@app.route("/api/scenes/<sid>", methods=["PUT"])
def api_scenes_update(sid):
    scene, err = custom_scenes_store.update(sid,
                                            request.get_json(force=True))
    if err:
        return jsonify({"error": err}), \
            404 if err == "unknown custom scene" else 400
    return jsonify(custom_scene_public(scene))


@app.route("/api/scenes/<sid>", methods=["DELETE"])
def api_scenes_delete(sid):
    if not custom_scenes_store.delete(sid):
        return jsonify({"error": "unknown custom scene"}), 404
    return jsonify({"ok": True})


def _emergency_static_frame(rgb):
    """Send one static colour to every known light (turn on first).
    Direct UDP — no engine threads involved. Fire-and-forget: the
    stop must land within 1 s even when a light never replies, so
    neither send waits for a reply."""
    with devices_lock:
        targets = list(devices.values())
    for d in targets:
        try:
            udp_send(d["ip"], cmd_turn(1), timeout=0.5, wait_reply=False)
            udp_send(d["ip"], cmd_color(*rgb), timeout=0.5, wait_reply=False)
        except Exception:
            pass


@app.route("/api/emergency-stop", methods=["POST"])
def api_emergency_stop():
    """One big stop: halt every engine, land a calm static frame,
    disarm the scheduler (Sprint 3). Never 500s: failures are
    reported in the summary, not as an error."""
    ctx = {
        "stop_scene": engine.stop,
        "stop_effects": lambda: (effects.stop_all(),
                                 segment_engine.stop_all()),
        "stop_music_sync": lambda: (music_sync.stop(), sync_stop(),
                                    auto_choreographer.stop()),
        "stop_sequence": sequence_engine.stop,
        "stop_show": show_runner.stop,
        "send_static_frame": _emergency_static_frame,
        "set_scheduler_disarmed": scheduler.disable,
    }
    return jsonify(emergency_stop_all(ctx))


@app.route("/api/status", methods=["GET"])
def api_status():
    _sync_show_runner()
    _sync_scheduler()
    with devices_lock:
        count = len(devices)
    layout = layout_store.get()
    return jsonify({"version": VERSION, "devices": count, "scene": engine.status(),
                    "effects": effects.status(),
                    "segments": segment_engine.status(),
                    "rooms": len(rooms), "zones": len(zones),
                    "sync": sync_status_public(),
                    "music_sync": music_sync.status(),
                    "ma": ma_client.status(),
                    "presets": len(presets_store.list()),
                    "sequences": sequence_engine.status(),
                    "shows": show_runner.status(),
                    "schedule": scheduler.status(),
                    "show_state": show_state.status(),
                    "layout": {"regions": len(layout.get("regions", [])),
                               "lights": len(layout.get("lights", {})),
                               "outline": layout.get("outline")},
                    "custom_scenes": len(custom_scenes_store.list()),
                    "preview": previewer.last or
                    {"devices": {}, "source": "idle", "frame_id": 0}})



def _preview_frames():
    """Engine frames for the preview, highest priority first.

    Only a running engine counts — a stopped engine's last frame is
    stale (same rule as _current_frame). A show runs through the
    SequenceEngine, so the sequence frame is passed under both the
    "sequence" and the "show" keys. Effects report their frame via
    EffectEngine.last_frame (Sprint 5, §3), so the preview now
    shows candle/fireplace colours instead of falling through to
    idle while an effect runs.
    """
    frames = {"music_sync": {}, "sequence": {}, "show": {},
              "scene": {}, "effects": {}}
    try:
        if music_sync.status().get("running"):
            frames["music_sync"] = _engine_last_frame(music_sync)
    except Exception:
        pass
    try:
        if sequence_engine.status().get("running"):
            frames["sequence"] = _engine_last_frame(sequence_engine)
            frames["show"] = frames["sequence"]
    except Exception:
        pass
    try:
        if engine.status().get("active"):
            frames["scene"] = _engine_last_frame(engine)
    except Exception:
        pass
    try:
        if effects.status():
            frames["effects"] = _engine_last_frame(effects)
    except Exception:
        pass
    try:
        seg_frame = segment_engine.last_frame
        if seg_frame:
            frames["effects"] = dict(frames["effects"], **seg_frame)
    except Exception:
        pass
    return frames


@app.route("/api/preview", methods=["GET"])
def api_preview():
    with devices_lock:
        known = [dict(d) for d in devices.values()]
    return jsonify(previewer.build(_preview_frames(), layout_store.get(),
                                   known))


# ----------------------------------------------------------------------------
# Rooms and Zones — persistent spaces, any light in any combination.
# No exclusions are enforced: the user decides what goes where.
# ----------------------------------------------------------------------------

DATA_DIR = os.path.join(APP_HOME, "data")
STORE_PATH = os.path.join(DATA_DIR, "store.json")
store_lock = threading.Lock()
rooms = {}   # id -> {"id", "name", "device_ids": [...]}
zones = {}   # id -> {"id", "name", "device_ids": [...]}


def load_store():
    """Load rooms/zones from disk (tolerates a missing/corrupt file)."""
    global rooms, zones
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        if os.path.exists(STORE_PATH):
            with open(STORE_PATH) as f:
                data = json.load(f)
            rooms = data.get("rooms", {}) or {}
            zones = data.get("zones", {}) or {}
    except Exception:
        rooms, zones = {}, {}


def save_store():
    """Atomic write: temp file + rename, so a crash can't corrupt it."""
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = STORE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"rooms": rooms, "zones": zones}, f, indent=2)
    os.replace(tmp, STORE_PATH)


load_store()


# ----------------------------------------------------------------------------
# Per-light (segment) control — see segments.py.
# ----------------------------------------------------------------------------

def _device_ip(device_id):
    with devices_lock:
        dev = devices.get(device_id)
    return dev["ip"] if dev else None


segment_store = seg.SegmentConfigStore(os.path.join(DATA_DIR, "segments.json"))
segment_engine = seg.SegmentEngine(seg.RazerTransport(DEVICE_PORT),
                                   _device_ip, segment_store.get)


def _stop_engines_for_segments(dev_ids):
    """Per-light runs own their lights: stop engines that would fight."""
    engine.stop()
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    for d in dev_ids:
        effects.stop(d)


def _segments_state():
    return {"kinds": seg.KINDS, "effects": seg.EFFECTS,
            "defaults": seg.public_params(
                seg.normalise_params(seg.DEFAULT_PARAMS)),
            "config": segment_store.all(),
            "status": segment_engine.status(),
            "now": time.time()}


@app.route("/api/segments", methods=["GET"])
def api_segments():
    return jsonify(_segments_state())


@app.route("/api/devices/<dev_id>/segments/config", methods=["PUT"])
def api_segments_config_put(dev_id):
    if _device_ip(dev_id) is None:
        return jsonify({"error": "unknown device"}), 404
    body = request.get_json(force=True, silent=True) or {}
    segment_engine.release(dev_id)
    cfg, err = segment_store.set(dev_id, body)
    if err:
        return jsonify({"error": err}), 400
    return jsonify(cfg)


@app.route("/api/devices/<dev_id>/segments/config", methods=["DELETE"])
def api_segments_config_delete(dev_id):
    segment_engine.release(dev_id)
    segment_store.delete(dev_id)
    return jsonify({"ok": True})


def _segment_play(dev_ids, effect, params, chain):
    _stop_engines_for_segments(dev_ids)
    for d in dev_ids:
        ip = _device_ip(d)
        if ip:
            udp_send(ip, cmd_turn(1), timeout=0.5, wait_reply=False)
    st, err = segment_engine.play(dev_ids, effect, params, chain=chain)
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"ok": True, "status": st, "now": time.time()})


@app.route("/api/segments/play", methods=["POST"])
def api_segments_play():
    """Body: {device_ids: [...], effect, params: {...}, chain: bool}."""
    body = request.get_json(force=True, silent=True) or {}
    ids = body.get("device_ids") or []
    if not isinstance(ids, list) or not ids:
        return jsonify({"error": "device_ids required"}), 400
    return _segment_play([str(i) for i in ids], body.get("effect"),
                         body.get("params") or {}, bool(body.get("chain")))


@app.route("/api/devices/<dev_id>/segments/paint", methods=["POST"])
def api_segments_paint(dev_id):
    """Body: {pixels: ["#rrggbb", ...]} — one colour per light."""
    body = request.get_json(force=True, silent=True) or {}
    pixels = body.get("pixels")
    if not isinstance(pixels, list) or not pixels:
        return jsonify({"error": "pixels required"}), 400
    return _segment_play([dev_id], "static", {"pixels": pixels}, False)


@app.route("/api/devices/<dev_id>/segments/identify", methods=["POST"])
def api_segments_identify(dev_id):
    """First light red, last light blue, the rest dim green — so the
    owner can check the light count and which end is the start."""
    cfg = segment_store.get(dev_id)
    if not cfg:
        return jsonify({"error": "no light layout set up"}), 400
    n = cfg["count"]
    pixels = ["#003c00"] * n
    pixels[0] = "#ff0000"
    pixels[-1] = "#0000ff"   # "reverse" is applied by the engine, so
    # red marks the start as the owner sees it: flip "reverse" until
    # red sits at the end the effects should start from.
    return _segment_play([dev_id], "static", {"pixels": pixels}, False)


@app.route("/api/segments/stop", methods=["POST"])
def api_segments_stop():
    """Body: {device_ids: [...]} or {} for every per-light run."""
    body = request.get_json(force=True, silent=True) or {}
    ids = body.get("device_ids")
    segment_engine.stop(ids if isinstance(ids, list) else None)
    return jsonify({"ok": True, "status": segment_engine.status()})

# ----------------------------------------------------------------------------
# Sprint 4 (layout / preview / custom scenes) stores.
#
# Layout and custom-scene stores live in data/ like the other
# stores; the previewer is in-memory only (its frame_id resets on
# restart — the UI treats frame_id 0 as a fresh baseline).
# ----------------------------------------------------------------------------

def _layout_zone_sync(dev_id, zone_id, region_zone_ids):
    """Move a placed light between zones (called by LayoutStore).

    Removes the light from every region-zone, adds it to zone_id
    when given, and saves through the same save_store() the zone
    routes use. A region naming a zone that no longer exists is
    skipped — the layout still records the zone_id.
    """
    with store_lock:
        for zid in region_zone_ids:
            zone = zones.get(zid)
            if zone and dev_id in zone.get("device_ids", []):
                zone["device_ids"].remove(dev_id)
        if zone_id:
            zone = zones.get(zone_id)
            if zone and dev_id not in zone.get("device_ids", []):
                zone["device_ids"].append(dev_id)
        save_store()


layout_store = LayoutStore(os.path.join(DATA_DIR, "layout.json"),
                           zone_sync=_layout_zone_sync)
custom_scenes_store = CustomScenesStore(
    os.path.join(DATA_DIR, "custom_scenes.json"))
previewer = Previewer()


# ----------------------------------------------------------------------------
# Music Assistant + music sync (design §4, §5, §7, §9)
# ----------------------------------------------------------------------------

def ma_config():
    """Music Assistant connection from env or data/ma.json (never from chat)."""
    cfg = {"url": os.environ.get("MA_URL", "ws://127.0.0.1:8095/ws"),
           "token": os.environ.get("MA_TOKEN", "")}
    try:
        ma_json = os.path.join(DATA_DIR, "ma.json")
        if os.path.exists(ma_json):
            with open(ma_json) as f:
                cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


_ma_cfg = ma_config()
ma_client = MusicAssistantClient(_ma_cfg["url"], _ma_cfg["token"])
beat_clock = BeatClock(os.path.join(DATA_DIR, "analysis"))
presets_store = PresetsStore(os.path.join(DATA_DIR, "presets.json"))


def _ma_now_playing():
    """Current MA track (or None) — the beat clock's track source."""
    try:
        return ma_client.now_playing()
    except Exception:
        return None


music_sync = MusicSyncEngine(send_color, beat_clock,
                            track_provider=_ma_now_playing)


# Live audio tap (Sprint 3, design §5 Option B): optional, off by
# default. Config in data/live_tap.json; no config -> the tap
# stays off and Option A/C behaviour is unchanged.
_live_tap = None
try:
    _tap_cfg = load_tap_config(DATA_DIR)
except ValueError as e:
    print("live tap config ignored: %s" % e)
    _tap_cfg = None
if _tap_cfg is not None:
    try:
        _live_tap = LiveAudioTap(_tap_cfg)
        _live_tap.start()
        beat_clock.set_live_tap(_live_tap)
    except Exception as e:
        print("live tap failed to start: %s" % e)
        _live_tap = None

auto_choreographer = AutoChoreographer()


# ----------------------------------------------------------------------------
# Sequences & shows (Sprint 2 — Choreography)
# ----------------------------------------------------------------------------

def _sequence_device_resolver(track):
    """Device ids for one sequence track.

    ``target_type`` "all" -> every known light; "room"/"zone" -> the
    group's device ids (a missing group resolves to no lights);
    anything else -> no lights. A track may also name its lights
    directly with ``devices`` / ``device_ids``.
    """
    if not isinstance(track, dict):
        return []
    ttype = track.get("target_type") or track.get("type")
    if ttype is None:
        if isinstance(track.get("devices"), list):
            return [d for d in track["devices"] if isinstance(d, str)]
        if isinstance(track.get("device_ids"), list):
            return [d for d in track["device_ids"] if isinstance(d, str)]
        if track.get("room"):
            ttype, tid = "room", track.get("room")
        elif track.get("zone"):
            ttype, tid = "zone", track.get("zone")
        else:
            return []
        return _sequence_device_resolver({"target_type": ttype,
                                          "target_id": tid})
    if ttype == "all":
        with devices_lock:
            return list(devices.keys())
    if ttype in ("room", "zone"):
        tid = (track.get("target_id") or track.get("target")
               or track.get("id") or track.get("room")
               or track.get("zone") or "")
        table = rooms if ttype == "room" else zones
        g = table.get(tid)
        if not g:
            return []
        return list(g.get("device_ids") or [])
    return []


sequences_store = SequencesStore(os.path.join(DATA_DIR, "sequences"))
sequence_engine = SequenceEngine(send_color, beat_clock,
                                 _sequence_device_resolver)
shows_store = ShowsStore(os.path.join(DATA_DIR, "shows.json"))
show_runner = ShowRunner(sequence_engine, sequences_store, shows_store,
                         ma_client, beat_clock)


# Plexamp direct following (Sprint 3, design §6 layer 2): follows
# Plex sessions outside Music Assistant. OFF by default — enabled
# via data/plexamp.json or PLEX_URL/PLEX_TOKEN. Callbacks run in
# the client's poll thread and only touch the beat clock / music
# sync, never the lights directly.
def _plexamp_on_track(track):
    """Plexamp started playing: anchor the beat clock and start a
    default pulse show on all lights (unless one is already
    running)."""
    beat_clock.set_track(track)
    if not music_sync.status().get("running"):
        with devices_lock:
            members = list(devices.values())
        for d in members:
            udp_send(d["ip"], cmd_turn(1), timeout=0.5)
        music_sync.start("pulse", {"source": "plexamp"},
                         [d["id"] for d in members],
                         [(255, 190, 60), (255, 150, 30), (255, 220, 130)])


def _plexamp_on_stop():
    """Plexamp paused/stopped: stop music sync, leaving the last
    frame on the lights (settle, not dark)."""
    music_sync.stop()
    auto_choreographer.stop()


plexamp_client = PlexampClient(os.path.join(DATA_DIR, "plexamp.json"),
                               on_track=_plexamp_on_track,
                               on_stop=_plexamp_on_stop)
plexamp_client.start()  # no-op unless enabled and configured


# ----------------------------------------------------------------------------
# Schedule & show state (Sprint 3 — "The show runs itself")
#
# The scheduler starts/stops shows on a calendar; the state machine
# tracks what the house is doing (off / attract / show). Attract is
# a gentle slow fade through a calm warm palette on the existing
# scene engine — no new engine. "Off" settles the lights to a calm
# static warm scene: never dark, never strobing.
# ----------------------------------------------------------------------------

schedule_store = ScheduleStore(os.path.join(DATA_DIR, "schedule.json"))

ATTRACT_SCENE = {
    "id": "attract",
    "name": "Attract",
    "palette": [(255, 190, 110), (255, 150, 70), (255, 210, 150)],
    "pattern": "fade",
    "speed": 0.25,
}
SETTLE_COLOR = (255, 175, 95)  # warm amber, calm static


def _all_device_ids():
    with devices_lock:
        return list(devices.keys())


def _turn_on(dev_ids):
    for d in dev_ids:
        with devices_lock:
            dev = devices.get(d)
        if dev:
            udp_send(dev["ip"], cmd_turn(1), timeout=0.5)


def _start_attract():
    """Attract mode: gentle slow loop on the scene engine."""
    dev_ids = _all_device_ids()
    if not dev_ids:
        return
    _turn_on(dev_ids)
    engine.start(ATTRACT_SCENE, dev_ids, speed=0.25)


def _settle_lights():
    """'off' state: everything stopped, lights on a calm static scene."""
    engine.stop()
    effects.stop_all()
    segment_engine.stop_all()
    music_sync.stop()
    auto_choreographer.stop()
    sync_stop()
    sequence_engine.stop()
    show_runner.stop()
    dev_ids = _all_device_ids()
    _turn_on(dev_ids)
    for d in dev_ids:
        try:
            send_color(d, *SETTLE_COLOR)
        except Exception:
            pass


def _clear_attract():
    """A show is starting: stop the attract loop (scene engine)."""
    engine.stop()


show_state = ShowStateMachine(on_attract=_start_attract,
                              on_settle=_settle_lights,
                              on_clear=_clear_attract)


def _scheduler_start_show(show_id):
    """Scheduler callback: start a show the way the show route does.

    Returns True when the show started, False when it could not
    (unknown show, engine error) so the scheduler does not retry
    it all window long.
    """
    show = shows_store.get(show_id)
    if not show:
        return False
    engine.stop()
    effects.stop_all()
    music_sync.stop()
    auto_choreographer.stop()
    sync_stop()
    sequence_engine.stop()
    show_runner.stop()
    _turn_on(_show_device_ids(show))
    try:
        _sync_show_runner()
        show_runner.start(show_id)
    except Exception:
        return False
    _note_show_started({"show": show_id})
    return True


def _scheduler_stop_show():
    """Scheduler callback: stop the running show at its stop time."""
    show_runner.stop()
    sequence_engine.stop()
    _note_show_stopped()


def _scheduler_is_running():
    try:
        return bool(show_runner.status().get("running"))
    except Exception:
        return False


scheduler = Scheduler(schedule_store, _scheduler_start_show,
                      _scheduler_stop_show, _scheduler_is_running)


def _sync_scheduler():
    """Point the scheduler at the current schedule store.

    Mirrors _sync_show_runner: the routes read the module global
    at call time (so tests can rebind the store to a temporary
    directory), and the scheduler must never be shadowed by its
    construction-time store.
    """
    scheduler._store = schedule_store


def _idle_show_state(now=None):
    """State to settle into after a stop.

    'attract' 06:00-23:00, 'off' late night. A schedule entry
    currently in its window keeps the house gently lit (attract)
    even late at night — the schedule says the show belongs here.
    """
    try:
        tz = get_tzinfo(schedule_store.config.get("timezone"))
        now = now or datetime.datetime.now(tz)
        if scheduler.active_entry(now) is not None:
            return "attract"
        return "attract" if 6 <= now.hour < 23 else "off"
    except Exception:
        return "attract"


def _note_show_started(detail=None):
    """A sequence/show/music-sync started: state -> 'show'.

    Never breaks the route it is called from: an illegal
    transition is swallowed (the state machine's table decides
    what is legal, the route's response shape never changes).
    """
    try:
        show_state.set_state("show", detail=detail)
    except ValueError:
        pass


def _note_show_stopped():
    """A sequence/show/music-sync stopped: settle to attract/off.

    Only when nothing is still driving the lights — a stop route
    for one engine must not settle the house while another engine
    is still playing. When the state already is the idle state
    (a scene replaced the attract loop), refresh it so the loop
    actually runs again instead of just keeping the label.
    """
    try:
        if (sequence_engine.status().get("running")
                or show_runner.status().get("running")
                or music_sync.status().get("running")
                or engine.status().get("active")):
            return
    except Exception:
        pass
    try:
        target = _idle_show_state()
        if show_state.state == target:
            show_state.refresh()
        else:
            show_state.set_state(target)
    except ValueError:
        pass


def _engine_last_frame(engine_obj):
    """Last sent frame of an engine ({device_id: (r, g, b)}), or {}."""
    try:
        frame = getattr(engine_obj, "last_frame", None)
        if frame is None:
            frame = getattr(engine_obj, "_last_frame", None)
        if isinstance(frame, dict):
            return dict(frame)
    except Exception:
        pass
    return {}


def _current_frame():
    """Frame currently on the lights, from the running engine.

    Checked in hand-off order: music sync, sequence engine, scene
    engine. Only a running engine counts — a stopped engine's last
    frame is stale.
    """
    try:
        if music_sync.status().get("running"):
            frame = _engine_last_frame(music_sync)
            if frame:
                return frame
    except Exception:
        pass
    try:
        if sequence_engine.status().get("running"):
            frame = _engine_last_frame(sequence_engine)
            if frame:
                return frame
    except Exception:
        pass
    try:
        if engine.status().get("active"):
            frame = _engine_last_frame(engine)
            if frame:
                return frame
    except Exception:
        pass
    return {}


def _parse_transition(body):
    """Parse an optional ``"transition"`` request body field.

    Returns ``(Crossfade | None, error | None)``. "cut" (or absent)
    means no blending. "crossfade" blends from the frame currently
    on the lights over 1–4 beats; with nothing running it behaves
    like a cut. An invalid type or beat count is a 400 error.
    """
    body = body or {}
    t = body.get("transition")
    if not t:
        return None, None
    if not isinstance(t, dict):
        return None, "transition must be an object"
    ttype = t.get("type", "crossfade")
    if ttype == "cut":
        return None, None
    if ttype != "crossfade":
        return None, "transition type must be 'cut' or 'crossfade'"
    beats = t.get("beats", 2)
    try:
        beats = int(beats)
    except (TypeError, ValueError):
        return None, "transition beats must be an integer between 1 and 4"
    if beats < 1 or beats > 4:
        return None, "transition beats must be between 1 and 4"
    from_frame = _current_frame()
    if not from_frame:
        return None, None
    try:
        bpm = beat_clock.bpm
    except Exception:
        bpm = None
    return Crossfade(from_frame, beats, bpm or 120), None


def _clean_ids(ids):
    out = []
    for i in ids or []:
        if isinstance(i, str) and i.strip() and i not in out:
            out.append(i)
    return out


def _group_or_404(kind, gid):
    table = rooms if kind == "room" else zones
    g = table.get(gid)
    if not g:
        return None, (jsonify({"error": "unknown %s" % kind}), 404)
    return g, None


def _group_members(gid_list):
    """Member device dicts for a group (skips lights not currently known)."""
    with devices_lock:
        return [devices[i] for i in gid_list if i in devices]


def _group_apply(g, body, action):
    """Fan a power/brightness/colour/colour-temp command out to members."""
    members = _group_members(g["device_ids"])
    engine.stop()                 # manual group control stops any scene
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    for d in members:
        effects.stop(d["id"])
    for d in members:
        try:
            if action == "power":
                udp_send(d["ip"], cmd_turn(1 if body.get("on") else 0), timeout=0.5)
            elif action == "brightness":
                udp_send(d["ip"], cmd_brightness(body.get("value", 100)), timeout=0.5)
            elif action == "color":
                udp_send(d["ip"], cmd_color(body.get("r", 255), body.get("g", 255),
                                            body.get("b", 255)), timeout=0.5)
            elif action == "color-temp":
                udp_send(d["ip"], cmd_color_temp(body.get("kelvin", 4000)), timeout=0.5)
        except Exception:
            pass
    return jsonify({"ok": True, "members": len(members)})


def _spaces_for(device_id):
    with store_lock:
        r = [g["id"] for g in rooms.values() if device_id in g["device_ids"]]
        z = [g["id"] for g in zones.values() if device_id in g["device_ids"]]
    return r, z


@app.route("/api/rooms", methods=["GET"])
def api_rooms_list():
    with store_lock:
        return jsonify(list(rooms.values()))


@app.route("/api/rooms", methods=["POST"])
def api_rooms_create():
    body = request.get_json(force=True)
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    with store_lock:
        gid = uuid.uuid4().hex[:8]
        rooms[gid] = {"id": gid, "name": name,
                      "device_ids": _clean_ids(body.get("device_ids"))}
        save_store()
        return jsonify(rooms[gid])


@app.route("/api/rooms/<gid>", methods=["PUT"])
def api_rooms_update(gid):
    body = request.get_json(force=True)
    with store_lock:
        g = rooms.get(gid)
        if not g:
            return jsonify({"error": "unknown room"}), 404
        if body.get("name") is not None:
            g["name"] = (body.get("name") or "").strip() or g["name"]
        if body.get("device_ids") is not None:
            g["device_ids"] = _clean_ids(body.get("device_ids"))
        save_store()
        return jsonify(g)


@app.route("/api/rooms/<gid>", methods=["DELETE"])
def api_rooms_delete(gid):
    with store_lock:
        if gid not in rooms:
            return jsonify({"error": "unknown room"}), 404
        del rooms[gid]
        save_store()
    return jsonify({"ok": True})


@app.route("/api/zones", methods=["GET"])
def api_zones_list():
    with store_lock:
        return jsonify(list(zones.values()))


@app.route("/api/zones", methods=["POST"])
def api_zones_create():
    body = request.get_json(force=True)
    name = (body.get("name") or "").strip()
    if not name:
        return jsonify({"error": "name required"}), 400
    with store_lock:
        gid = uuid.uuid4().hex[:8]
        zones[gid] = {"id": gid, "name": name,
                      "device_ids": _clean_ids(body.get("device_ids"))}
        save_store()
        return jsonify(zones[gid])


@app.route("/api/zones/<gid>", methods=["PUT"])
def api_zones_update(gid):
    body = request.get_json(force=True)
    with store_lock:
        g = zones.get(gid)
        if not g:
            return jsonify({"error": "unknown zone"}), 404
        if body.get("name") is not None:
            g["name"] = (body.get("name") or "").strip() or g["name"]
        if body.get("device_ids") is not None:
            g["device_ids"] = _clean_ids(body.get("device_ids"))
        save_store()
        return jsonify(g)


@app.route("/api/zones/<gid>", methods=["DELETE"])
def api_zones_delete(gid):
    with store_lock:
        if gid not in zones:
            return jsonify({"error": "unknown zone"}), 404
        del zones[gid]
        save_store()
    return jsonify({"ok": True})


@app.route("/api/layout", methods=["GET"])
def api_layout_get():
    return jsonify(layout_store.get())


@app.route("/api/layout", methods=["PUT"])
def api_layout_put():
    layout, err = layout_store.put(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(layout)


@app.route("/api/layout/lights/<dev_id>/place", methods=["POST"])
def api_layout_place(dev_id):
    with devices_lock:
        dev = devices.get(dev_id)
    if not dev:
        return jsonify({"error": "unknown device"}), 404
    body = request.get_json(force=True)
    if not isinstance(body, dict):
        return jsonify({"error": "body must be an object"}), 400
    x, y = body.get("x"), body.get("y")
    if isinstance(x, bool) or isinstance(y, bool) or \
            not isinstance(x, (int, float)) or \
            not isinstance(y, (int, float)) or \
            not 0 <= x <= 100 or not 0 <= y <= 100:
        return jsonify({"error": "x/y must be numbers in [0, 100]"}), 400
    try:
        result = layout_store.place_light(dev_id, x, y)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    zone_name = None
    if result["zone_id"]:
        with store_lock:
            zone = zones.get(result["zone_id"])
        zone_name = zone["name"] if zone else None
    return jsonify({"dev_id": result["dev_id"], "x": result["x"],
                    "y": result["y"], "zone_id": result["zone_id"],
                    "zone_name": zone_name})


@app.route("/api/layout/zones", methods=["GET"])
def api_layout_zones():
    with store_lock:
        zone_list = list(zones.values())
    return jsonify(zones_with_regions(layout_store.get(), zone_list))


# ---------------------------------------------------------------------------
# Layout background photo — a picture of the house drawn behind the
# layout canvas, so zone regions can be drawn over the real house.
# The file lives in DATA_DIR as layout-background.<ext>; the layout
# document only names it (validated as a plain filename in
# layout.validate_layout), never a path.
# ---------------------------------------------------------------------------

LAYOUT_BG_EXTS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                  ".png": "image/png", ".webp": "image/webp"}
LAYOUT_BG_MAX_BYTES = 5 * 1024 * 1024
LAYOUT_BG_PREFIX = "layout-background"


def _layout_bg_set(filename):
    """Record the background filename on the layout document."""
    doc = layout_store.get()
    doc["background"] = filename
    _cleaned, err = layout_store.put(doc)
    return err


@app.route("/api/layout/background", methods=["POST"])
def api_layout_background_upload():
    if "photo" not in request.files:
        return jsonify({"error": "no photo file (field 'photo')"}), 400
    f = request.files["photo"]
    if not f.filename:
        return jsonify({"error": "empty filename"}), 400
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in LAYOUT_BG_EXTS:
        return jsonify(
            {"error": "photo must be a .jpg, .png or .webp image"}), 400
    data = f.read(LAYOUT_BG_MAX_BYTES + 1)
    if len(data) > LAYOUT_BG_MAX_BYTES:
        return jsonify({"error": "photo must be under 5 MB"}), 400
    if not data:
        return jsonify({"error": "empty photo"}), 400
    os.makedirs(DATA_DIR, exist_ok=True)
    for old in os.listdir(DATA_DIR):
        if old.startswith(LAYOUT_BG_PREFIX + "."):
            try:
                os.remove(os.path.join(DATA_DIR, old))
            except OSError:
                pass
    filename = LAYOUT_BG_PREFIX + ext
    with open(os.path.join(DATA_DIR, filename), "wb") as fh:
        fh.write(data)
    err = _layout_bg_set(filename)
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"ok": True, "background": filename})


@app.route("/api/layout/background", methods=["GET"])
def api_layout_background_get():
    name = layout_store.get().get("background")
    if not isinstance(name, str) or "/" in name or "\\" in name:
        return jsonify({"error": "no background photo"}), 404
    if not os.path.isfile(os.path.join(DATA_DIR, name)):
        return jsonify({"error": "no background photo"}), 404
    return send_from_directory(DATA_DIR, name)


@app.route("/api/layout/background", methods=["DELETE"])
def api_layout_background_delete():
    name = layout_store.get().get("background")
    if isinstance(name, str) and name:
        try:
            os.remove(os.path.join(DATA_DIR, name))
        except OSError:
            pass
    err = _layout_bg_set(None)
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"ok": True})


@app.route("/api/rooms/<gid>/power", methods=["POST"])
def api_room_power(gid):
    g, err = _group_or_404("room", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "power")


@app.route("/api/rooms/<gid>/brightness", methods=["POST"])
def api_room_brightness(gid):
    g, err = _group_or_404("room", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "brightness")


@app.route("/api/rooms/<gid>/color", methods=["POST"])
def api_room_color(gid):
    g, err = _group_or_404("room", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "color")


@app.route("/api/rooms/<gid>/color-temp", methods=["POST"])
def api_room_color_temp(gid):
    g, err = _group_or_404("room", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "color-temp")


@app.route("/api/rooms/<gid>/scene", methods=["POST"])
def api_room_scene(gid):
    g, err = _group_or_404("room", gid)
    if err:
        return err
    body = request.get_json(force=True)
    scene = next((s for s in SCENES if s["id"] == body.get("scene")), None)
    if not scene:
        return jsonify({"error": "unknown scene"}), 404
    dev_ids = [d["id"] for d in _group_members(g["device_ids"])]
    effects.stop_all()
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    for d in _group_members(g["device_ids"]):
        udp_send(d["ip"], cmd_turn(1), timeout=0.5)
    engine.start(scene, dev_ids, body.get("speed"))
    return jsonify({"ok": True, "scene": scene["id"], "members": len(dev_ids)})


@app.route("/api/zones/<gid>/power", methods=["POST"])
def api_zone_power(gid):
    g, err = _group_or_404("zone", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "power")


@app.route("/api/zones/<gid>/brightness", methods=["POST"])
def api_zone_brightness(gid):
    g, err = _group_or_404("zone", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "brightness")


@app.route("/api/zones/<gid>/color", methods=["POST"])
def api_zone_color(gid):
    g, err = _group_or_404("zone", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "color")


@app.route("/api/zones/<gid>/color-temp", methods=["POST"])
def api_zone_color_temp(gid):
    g, err = _group_or_404("zone", gid)
    if err:
        return err
    return _group_apply(g, request.get_json(force=True), "color-temp")


@app.route("/api/zones/<gid>/scene", methods=["POST"])
def api_zone_scene(gid):
    g, err = _group_or_404("zone", gid)
    if err:
        return err
    body = request.get_json(force=True)
    scene = next((s for s in SCENES if s["id"] == body.get("scene")), None)
    if not scene:
        return jsonify({"error": "unknown scene"}), 404
    dev_ids = [d["id"] for d in _group_members(g["device_ids"])]
    effects.stop_all()
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    for d in _group_members(g["device_ids"]):
        udp_send(d["ip"], cmd_turn(1), timeout=0.5)
    engine.start(scene, dev_ids, body.get("speed"))
    return jsonify({"ok": True, "scene": scene["id"], "members": len(dev_ids)})


# ----------------------------------------------------------------------------
# Spotify sync — track-aware ambient sync, Spotify API only, no microphone.
#
# Honest limit, verified 2026-10-25: Spotify closed its audio-features and
# audio-analysis endpoints to new apps on 27 Nov 2024 (403). A new developer
# app therefore cannot get BPM or a beat grid from Spotify. What a new app
# CAN get is currently-playing (track, artists, album art, progress,
# play/pause) — so sync v1 is track-aware: palette changes with the track,
# colours move on an intensity-driven pulse, playback state pauses the
# motion. It is NOT beat-matched, and the UI says so. True beat scripts
# would need Spotify extended-quota access (apply via the developer
# dashboard; a personal project is unlikely to be approved) or a different
# audio source. The engine is structured so a timeline source can be
# plugged in later without changing the UI contract.
# ----------------------------------------------------------------------------

SPOTIFY_SCOPES = "user-read-currently-playing user-read-playback-state"
SPOTIFY_TOKEN_PATH = os.path.join(DATA_DIR, "spotify_token.json")
SPOTIFY_CONFIG_PATH = os.path.join(DATA_DIR, "spotify.json")
spotify_lock = threading.Lock()
spotify_token = None   # {"access_token","refresh_token","expires_at"}


def spotify_config():
    """Client credentials from env or data/spotify.json (never from chat)."""
    cfg = {"client_id": os.environ.get("SPOTIFY_CLIENT_ID", ""),
           "client_secret": os.environ.get("SPOTIFY_CLIENT_SECRET", ""),
           "redirect_uri": os.environ.get(
               "SPOTIFY_REDIRECT_URI",
               "http://localhost:8055/api/spotify/callback")}
    try:
        if os.path.exists(SPOTIFY_CONFIG_PATH):
            with open(SPOTIFY_CONFIG_PATH) as f:
                cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def _spotify_http(method, url, headers=None, data=None):
    req = urllib.request.Request(url, method=method,
                                 headers=headers or {}, data=data)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw) if raw else {}
        except Exception:
            return e.code, {"error": raw}
    except Exception as e:
        return 0, {"error": str(e)}


def _spotify_save_token(tok):
    global spotify_token
    tok = dict(tok)
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 30
    spotify_token = tok
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = SPOTIFY_TOKEN_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(tok, f)
    os.replace(tmp, SPOTIFY_TOKEN_PATH)


def _spotify_load_token():
    global spotify_token
    if spotify_token:
        return spotify_token
    try:
        if os.path.exists(SPOTIFY_TOKEN_PATH):
            with open(SPOTIFY_TOKEN_PATH) as f:
                spotify_token = json.load(f)
    except Exception:
        spotify_token = None
    return spotify_token


def spotify_access_token():
    """Valid access token, refreshing from the stored refresh token."""
    with spotify_lock:
        tok = _spotify_load_token()
        if not tok:
            return None
        if tok.get("expires_at", 0) > time.time():
            return tok["access_token"]
        if not tok.get("refresh_token"):
            return None
        cfg = spotify_config()
        basic = base64.b64encode(
            ("%s:%s" % (cfg["client_id"], cfg["client_secret"])).encode()
        ).decode()
        body = urllib.parse.urlencode({
            "grant_type": "refresh_token",
            "refresh_token": tok["refresh_token"]}).encode()
        status, data = _spotify_http(
            "POST", "https://accounts.spotify.com/api/token",
            {"Authorization": "Basic " + basic,
             "Content-Type": "application/x-www-form-urlencoded"}, body)
        if status != 200 or "access_token" not in data:
            return None
        data["refresh_token"] = data.get("refresh_token",
                                         tok["refresh_token"])
        _spotify_save_token(data)
        return data["access_token"]


def spotify_now_playing():
    """Currently-playing track, or None when nothing is playing."""
    token = spotify_access_token()
    if not token:
        return None, "spotify not linked"
    status, data = _spotify_http(
        "GET", "https://api.spotify.com/v1/me/player/currently-playing",
        {"Authorization": "Bearer " + token})
    if status == 204 or not data.get("item"):
        return None, None
    if status != 200:
        return None, data.get("error", {}).get("message", "spotify error")
    item = data["item"]
    images = (item.get("album") or {}).get("images") or []
    return {
        "track_id": item.get("id"),
        "name": item.get("name"),
        "artists": [a.get("name") for a in item.get("artists", [])],
        "album": (item.get("album") or {}).get("name"),
        "art_url": images[0]["url"] if images else None,
        "duration_ms": item.get("duration_ms"),
        "progress_ms": data.get("progress_ms"),
        "is_playing": data.get("is_playing"),
    }, None


@app.route("/api/spotify/status", methods=["GET"])
def api_spotify_status():
    cfg = spotify_config()
    linked = _spotify_load_token() is not None
    return jsonify({
        "configured": bool(cfg["client_id"] and cfg["client_secret"]),
        "linked": linked,
        "redirect_uri": cfg["redirect_uri"],
        "scopes": SPOTIFY_SCOPES,
    })


@app.route("/api/spotify/login", methods=["GET"])
def api_spotify_login():
    cfg = spotify_config()
    if not cfg["client_id"]:
        return jsonify({"error": "spotify not configured: set SPOTIFY_CLIENT_ID "
                                 "and SPOTIFY_CLIENT_SECRET, then restart"}), 400
    params = urllib.parse.urlencode({
        "client_id": cfg["client_id"],
        "response_type": "code",
        "redirect_uri": cfg["redirect_uri"],
        "scope": SPOTIFY_SCOPES,
        "show_dialog": "false"})
    return redirect("https://accounts.spotify.com/authorize?" + params)


@app.route("/api/spotify/callback", methods=["GET"])
def api_spotify_callback():
    code = request.args.get("code")
    err = request.args.get("error")
    if err or not code:
        return jsonify({"error": err or "no code"}), 400
    cfg = spotify_config()
    basic = base64.b64encode(
        ("%s:%s" % (cfg["client_id"], cfg["client_secret"])).encode()
    ).decode()
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": cfg["redirect_uri"]}).encode()
    status, data = _spotify_http(
        "POST", "https://accounts.spotify.com/api/token",
        {"Authorization": "Basic " + basic,
         "Content-Type": "application/x-www-form-urlencoded"}, body)
    if status != 200 or "access_token" not in data:
        return jsonify({"error": data}), 400
    with spotify_lock:
        _spotify_save_token(data)
    return redirect("/?spotify=linked")


@app.route("/api/spotify/disconnect", methods=["POST"])
def api_spotify_disconnect():
    global spotify_token
    with spotify_lock:
        spotify_token = None
        try:
            os.remove(SPOTIFY_TOKEN_PATH)
        except OSError:
            pass
    sync_stop()
    return jsonify({"ok": True})


@app.route("/api/sync/now", methods=["GET"])
def api_sync_now():
    # Music Assistant first (design §4); direct Spotify is the legacy fallback.
    track = _ma_now_playing()
    if track:
        return jsonify({"playing": track, "source": "music_assistant"})
    track, err = spotify_now_playing()
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"playing": track, "source": "spotify"})


# SYNC_PALETTES / HOGWARTS_PALETTES / ALL_PALETTES live in
# music_sync.py (imported above) so presets.py can resolve palette
# names too without a circular import.
SYNC_INTENSITY = {   # step seconds, brightness pulse depth
    "subtle": (4.0, 0.05),
    "moderate": (2.0, 0.10),
    "high": (1.0, 0.15),
    "intense": (0.5, 0.25),
}


class SpotifySync:
    """Ambient track-aware sync. No mic, no beat grid (see header note)."""

    def __init__(self, send_fn):
        self.send_fn = send_fn
        self.lock = threading.Lock()
        self.running = False
        self.thread = None
        self.target_type = "all"
        self.target_id = None
        self.intensity = "moderate"
        self.palette_mode = "auto"     # auto | preset name | custom
        self.palette = list(SYNC_PALETTES["Miami"])
        self.brightness = 100
        self.track = None
        self.error = None

    def _target_members(self):
        if self.target_type == "all":
            with devices_lock:
                return list(devices.values())
        table = rooms if self.target_type == "room" else zones
        g = table.get(self.target_id or "")
        if not g:
            return []
        return _group_members(g["device_ids"])

    def _hex(self, h):
        n = int(h.lstrip("#"), 16)
        return ((n >> 16) & 255, (n >> 8) & 255, n & 255)

    def start(self, target_type, target_id, intensity, palette_mode,
              palette, brightness):
        with self.lock:
            self.target_type = target_type
            self.target_id = target_id
            self.intensity = intensity if intensity in SYNC_INTENSITY \
                else "moderate"
            self.palette_mode = palette_mode
            if palette_mode in ALL_PALETTES:
                self.palette = list(ALL_PALETTES[palette_mode])
            elif palette_mode == "custom" and palette:
                self.palette = list(palette)
            self.brightness = max(1, min(100, int(brightness or 100)))
            self.error = None
            if self.running:
                return
            self.running = True
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def stop(self):
        with self.lock:
            self.running = False
        t = self.thread
        if t and t.is_alive():
            t.join(timeout=2)

    def _loop(self):
        step = 0
        last_poll = 0
        track = None
        while True:
            with self.lock:
                if not self.running:
                    return
                interval, depth = SYNC_INTENSITY[self.intensity]
                palette = list(self.palette)
                brightness = self.brightness
            now = time.time()
            if now - last_poll >= 2.0:
                last_poll = now
                try:
                    track, err = spotify_now_playing()
                except Exception as e:
                    track, err = None, str(e)
                with self.lock:
                    self.error = err
                    if track and track.get("track_id") != (
                            self.track or {}).get("track_id"):
                        # New track: auto mode rotates to the next preset.
                        if self.palette_mode == "auto":
                            names = list(ALL_PALETTES)
                            cur = names.index(self._auto_name) \
                                if hasattr(self, "_auto_name") else -1
                            self._auto_name = names[(cur + 1) % len(names)]
                            self.palette = list(
                                ALL_PALETTES[self._auto_name])
                            palette = list(self.palette)
                    if track:
                        self.track = track
                if track and not track.get("is_playing"):
                    time.sleep(0.5)
                    continue
            if track is None and last_poll:
                # Nothing playing: hold the lights, don't animate blind.
                time.sleep(0.5)
                continue
            members = self._target_members()
            if members and palette:
                for i, d in enumerate(members):
                    r, g, b = self._hex(palette[(step + i) % len(palette)])
                    # Brightness pulse: scale colour, no extra UDP message.
                    pulse = 1.0 - depth + depth * (
                        0.5 + 0.5 * math.sin(step * 1.7 + i))
                    scale = (brightness / 100.0) * pulse
                    try:
                        self.send_fn(d["id"], int(r * scale),
                                     int(g * scale), int(b * scale))
                    except Exception:
                        pass
            step += 1
            slept = 0.0
            while slept < interval:
                with self.lock:
                    if not self.running:
                        return
                time.sleep(0.1)
                slept += 0.1

    def status(self):
        with self.lock:
            return {"running": self.running,
                    "target_type": self.target_type,
                    "target_id": self.target_id,
                    "intensity": self.intensity,
                    "palette_mode": self.palette_mode,
                    "brightness": self.brightness,
                    "track": self.track,
                    "error": self.error}


sync = SpotifySync(send_color)


def sync_stop():
    sync.stop()


def sync_status_public():
    s = sync.status()
    return {"running": s["running"],
            "track": (s["track"] or {}).get("name") if s["track"] else None,
            "linked": _spotify_load_token() is not None}


@app.route("/api/sync/start", methods=["POST"])
def api_sync_start():
    if _spotify_load_token() is None:
        return jsonify({"error": "spotify not linked"}), 400
    body = request.get_json(force=True)
    target_type = body.get("target_type", "all")
    target_id = body.get("target_id")
    if target_type in ("room", "zone"):
        table = rooms if target_type == "room" else zones
        if target_id not in table:
            return jsonify({"error": "unknown target"}), 404
    elif target_type != "all":
        return jsonify({"error": "target_type must be room, zone or all"}), 400
    engine.stop()
    effects.stop_all()
    music_sync.stop()
    auto_choreographer.stop()
    sequence_engine.stop()
    show_runner.stop()
    sync.start(target_type, target_id, body.get("intensity", "moderate"),
               body.get("palette_mode", "auto"),
               body.get("palette"), body.get("brightness", 100))
    members = sync._target_members()
    for d in members:
        udp_send(d["ip"], cmd_turn(1), timeout=0.5)
    return jsonify({"ok": True, "members": len(members)})


@app.route("/api/sync/stop", methods=["POST"])
def api_sync_stop():
    sync_stop()
    return jsonify({"ok": True})


@app.route("/api/sync/status", methods=["GET"])
def api_sync_status():
    return jsonify(sync.status())


@app.route("/api/sync/palette", methods=["POST"])
def api_sync_palette():
    body = request.get_json(force=True)
    colors = body.get("colors")
    if not colors or not isinstance(colors, list):
        return jsonify({"error": "colors[] required"}), 400
    with sync.lock:
        sync.palette = [c for c in colors if isinstance(c, str)][:8]
        sync.palette_mode = "custom"
    return jsonify({"ok": True, "palette": sync.palette})


# ----------------------------------------------------------------------------
# Music Assistant (design §4) — now-playing, players, playback control.
# ----------------------------------------------------------------------------

@app.route("/api/music/status", methods=["GET"])
def api_music_status():
    return jsonify({
        "ma": ma_client.status(),
        "now_playing": _ma_now_playing(),
        "beat": beat_clock.status(),
        "music_sync": music_sync.status(),
        "plexamp": plexamp_client.status(),
    })


@app.route("/api/plexamp/status", methods=["GET"])
def api_plexamp_status():
    return jsonify(plexamp_client.status())


@app.route("/api/plexamp/config", methods=["POST"])
def api_plexamp_config():
    body = request.get_json(force=True)
    if not isinstance(body, dict):
        return jsonify({"error": "config must be an object"}), 400
    cleaned, err = plexamp_client.apply_config(body)
    if err:
        return jsonify({"error": err}), 400
    return jsonify(plexamp_client.status())


@app.route("/api/music/players", methods=["GET"])
def api_music_players():
    if not ma_client.status()["connected"]:
        return jsonify({"error": "Music Assistant not connected"}), 503
    return jsonify(ma_client.players())


@app.route("/api/music/playlists", methods=["GET"])
def api_music_playlists():
    if not ma_client.status()["connected"]:
        return jsonify({"error": "Music Assistant not connected"}), 503
    return jsonify(ma_client.playlists())


@app.route("/api/music/play", methods=["POST"])
def api_music_play():
    body = request.get_json(force=True)
    if not ma_client.play_media(body.get("player_id"), body.get("uri"),
                                body.get("name")):
        return jsonify({"error": "Music Assistant could not start "
                                 "playback"}), 502
    return jsonify({"ok": True})


# ----------------------------------------------------------------------------
# Music sync engine (design §7, §8)
# ----------------------------------------------------------------------------

def _resolve_target(target_type, target_id):
    """Member device dicts for a target (all / room / zone)."""
    if target_type == "all":
        with devices_lock:
            return list(devices.values())
    table = rooms if target_type == "room" else zones
    g = table.get(target_id or "")
    if not g:
        return []
    return _group_members(g["device_ids"])


@app.route("/api/music-sync/start", methods=["POST"])
def api_music_sync_start():
    body = request.get_json(force=True)
    pattern = body.get("pattern", "pulse")
    if pattern not in PATTERNS:
        return jsonify({"error": "pattern must be one of %s"
                                 % (", ".join(PATTERNS),)}), 400
    target_type = body.get("target_type", "all")
    target_id = body.get("target_id")
    if target_type in ("room", "zone"):
        table = rooms if target_type == "room" else zones
        if target_id not in table:
            return jsonify({"error": "unknown target"}), 404
    elif target_type != "all":
        return jsonify({"error": "target_type must be room, zone or all"}), 400
    transition, err = _parse_transition(body)
    if err:
        return jsonify({"error": err}), 400
    members = _resolve_target(target_type, target_id)
    palette = body.get("palette") or None
    if palette:
        try:
            palette = [tuple(int(h.lstrip("#")[i:i + 2], 16)
                             for i in (0, 2, 4)) for h in palette]
        except (ValueError, TypeError):
            palette = None
    if not palette:
        scene = next((s for s in SCENES if s["id"] == body.get("scene_id")),
                     None)
        palette = list(scene["palette"]) if scene else \
            [tuple(int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
             for c in SYNC_PALETTES["Party"]]
    engine.stop()
    effects.stop_all()
    sync_stop()
    sequence_engine.stop()
    show_runner.stop()
    for d in members:
        udp_send(d["ip"], cmd_turn(1), timeout=0.5)
    music_sync.start(pattern, body.get("params") or {},
                     [d["id"] for d in members], palette,
                     preset_id=body.get("preset_id"),
                     scene_id=body.get("scene_id"),
                     transition=transition)
    _note_show_started({"pattern": pattern})
    return jsonify({"ok": True, "pattern": pattern,
                    "members": len(members)})


@app.route("/api/music-sync/stop", methods=["POST"])
def api_music_sync_stop():
    music_sync.stop()
    auto_choreographer.stop()
    _sync_scheduler()
    scheduler.manual_stop()
    _note_show_stopped()
    return jsonify({"ok": True})


@app.route("/api/music-sync/status", methods=["GET"])
def api_music_sync_status():
    return jsonify(music_sync.status())

@app.route("/api/music-sync/auto", methods=["POST"])
def api_music_sync_auto():
    body = request.get_json(force=True) or {}
    # Target: "target_type"/"target_id" (music-sync style) or a single
    # "target" string "all" / "room:<id>" / "zone:<id>" (UI style).
    _tgt = body.get("target")
    if isinstance(_tgt, str) and _tgt:
        _parts = _tgt.split(":", 1)
        body = dict(body)
        body["target_type"] = _parts[0]
        body["target_id"] = _parts[1] if len(_parts) > 1 else None
    target_type = body.get("target_type", "all")
    target_id = body.get("target_id")
    if target_type in ("room", "zone"):
        table = rooms if target_type == "room" else zones
        if target_id not in table:
            return jsonify({"error": "unknown target"}), 404
    elif target_type != "all":
        return jsonify({"error": "target_type must be room, zone or all"}), 400
    strobe_allowed = body.get("strobe_allowed", False)
    if not isinstance(strobe_allowed, bool):
        return jsonify({"error": "strobe_allowed must be true/false"}), 400
    bpm = body.get("bpm")
    duration = body.get("duration")
    try:
        if bpm is not None:
            bpm = float(bpm)
        if duration is not None:
            duration = float(duration)
    except (TypeError, ValueError):
        return jsonify({"error": "bpm/duration must be numbers"}), 400
    # Track: explicit body["track"] (dict, or an id string matching the
    # current MA track) else MA now-playing.
    track = body.get("track")
    if isinstance(track, str):
        now = _ma_now_playing()
        track = now if now and (now.get("track_id") == track
                                or now.get("uri") == track) else None
        if track is None:
            return jsonify({"error": "track not playing: %s"
                                     % body["track"]}), 404
    if track is None:
        track = _ma_now_playing()
    if track is None and bpm is None and duration is None:
        return jsonify({"error": "no track playing and no bpm/duration "
                                 "fallback given"}), 503
    # Analysis when the track is a local file; else BPM/duration plan.
    # Cache only: a full aubio analysis would block the request for
    # seconds. The engine warms the cache in the background once the
    # show starts, so the next track (or a re-start) plans from real
    # analysis; this run plans from the BPM.
    analysis = None
    local_path = (track or {}).get("local_path")
    if local_path:
        from audio.beatclock import cached_analysis
        analysis = cached_analysis(
            local_path, os.path.join(DATA_DIR, "analysis"))
    if track is not None:
        plan = plan_for_track(track, analysis=analysis,
                              strobe_allowed=strobe_allowed)
    else:
        plan = build_plan(bpm=bpm, duration=duration,
                          strobe_allowed=strobe_allowed)
    members = _resolve_target(target_type, target_id)
    # Palette by name ("Great Hall") or hex list; "auto" and anything
    # unrecognised fall back to Party. The old inline parse iterated
    # a name string character by character, so every named choice
    # silently became Party — resolve_palette is the fix.
    palette = resolve_palette(body.get("palette")) or \
        resolve_palette("Party")
    engine.stop()
    effects.stop_all()
    sync_stop()
    sequence_engine.stop()
    show_runner.stop()
    auto_choreographer.stop()
    for d in members:
        udp_send(d["ip"], cmd_turn(1), timeout=0.5)
    track_id = (track or {}).get("track_id") or (track or {}).get("uri")
    # The beat clock needs a BPM to lock, and the plan is the only
    # place one is known: analysis wins, then the track's own BPM,
    # then the body's, then the plan fallback (120). Without this the
    # clock has no source — MA tracks carry no local_path and no BPM
    # metadata — so strobe never fires, the musicbar shows no beat
    # lock, and the choreographer never switches segments.
    meta = (track or {}).get("metadata") or {}
    effective_bpm = ((analysis or {}).get("bpm")
                     or (track or {}).get("bpm")
                     or meta.get("bpm") or meta.get("tempo")
                     or bpm or FALLBACK_BPM)
    auto_choreographer.run(music_sync, [d["id"] for d in members],
                           palette, beat_clock, plan, track_id=track_id,
                           bpm=effective_bpm)
    return jsonify({"ok": True, "segments": len(plan), "plan": plan,
                    "members": len(members), "bpm": effective_bpm})


@app.route("/api/music-sync/auto/status", methods=["GET"])
def api_music_sync_auto_status():
    return jsonify(auto_choreographer.status())


# ----------------------------------------------------------------------------
# Beat-clock analysis (design §5: Option A pre-analysis, Option B
# live tap in audio/live_tap.py, Option C BPM fallback)
# ----------------------------------------------------------------------------

_scan_state = {"running": False, "analysed": 0, "skipped": 0, "errors": []}


@app.route("/api/music/analyze", methods=["POST"])
def api_music_analyze():
    """Analyse one local audio file (aubio) and cache it in data/analysis/."""
    from audio.beatclock import analyze_file
    body = request.get_json(force=True)
    path = (body.get("path") or "").strip()
    if not path:
        return jsonify({"error": "path required"}), 400
    analysis, err = analyze_file(path, os.path.join(DATA_DIR, "analysis"))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(analysis)


@app.route("/api/music/scan", methods=["POST"])
def api_music_scan():
    """Start a background scan of a library root (Option A pre-analysis)."""
    body = request.get_json(force=True)
    root = (body.get("root") or "").strip()
    if not root or not os.path.isdir(root):
        return jsonify({"error": "root must be an existing directory"}), 400
    if _scan_state["running"]:
        return jsonify({"ok": True, "status": "already running",
                        **_scan_state})

    def _run():
        from audio.beatclock import scan_library
        _scan_state.update({"running": True, "analysed": 0, "skipped": 0,
                            "errors": []})
        try:
            a, s, e = scan_library(
                root, os.path.join(DATA_DIR, "analysis"))
            _scan_state.update({"analysed": a, "skipped": s, "errors": e})
        finally:
            _scan_state["running"] = False

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"ok": True, "status": "started"})


@app.route("/api/music/scan", methods=["GET"])
def api_music_scan_status():
    return jsonify(_scan_state)


# ----------------------------------------------------------------------------
# Presets (design §9)
# ----------------------------------------------------------------------------

def _preset_device_ids(preset):
    """Device ids for a preset's rooms/zones/devices (no exclusions)."""
    lights = preset.get("lights") or {}
    ids = list(lights.get("devices") or [])
    for rid in lights.get("rooms") or []:
        g = rooms.get(rid)
        if g:
            ids.extend(g.get("device_ids") or [])
    for zid in lights.get("zones") or []:
        g = zones.get(zid)
        if g:
            ids.extend(g.get("device_ids") or [])
    seen = []
    for i in ids:
        if i not in seen:
            seen.append(i)
    if not seen:
        with devices_lock:
            seen = list(devices.keys())
    return seen


def _preset_palette(preset):
    """Palette for a preset: params override, else its scene, else Party.

    params.palette may be a hex list or a palette name ("Great Hall").
    """
    params = preset.get("params") or {}
    if params.get("palette"):
        pal = params["palette"]
        if isinstance(pal, str):
            pal = palette_hex(pal) or []
        out = []
        for h in pal:
            try:
                n = int(h.lstrip("#"), 16)
                out.append(((n >> 16) & 255, (n >> 8) & 255, n & 255))
            except (ValueError, TypeError):
                pass
        if out:
            return out
    scene = next((s for s in SCENES if s["id"] == preset.get("scene_id")),
                 None)
    if scene:
        return list(scene["palette"])
    return resolve_palette("Party")


@app.route("/api/presets", methods=["GET"])
def api_presets_list():
    tag = request.args.get("tag")
    fav = request.args.get("favorite")
    return jsonify(presets_store.list(tag=tag, favorite=fav))


@app.route("/api/presets", methods=["POST"])
def api_presets_create():
    preset, err = presets_store.create(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(preset), 201


@app.route("/api/presets/tags", methods=["GET"])
def api_presets_tags():
    return jsonify(presets_store.tags())


@app.route("/api/presets/<pid>", methods=["PUT"])
def api_presets_update(pid):
    preset, err = presets_store.update(pid, request.get_json(force=True))
    if err:
        return jsonify({"error": err}), \
            404 if err == "unknown preset" else 400
    return jsonify(preset)


@app.route("/api/presets/<pid>", methods=["DELETE"])
def api_presets_delete(pid):
    if not presets_store.delete(pid):
        return jsonify({"error": "unknown preset"}), 404
    return jsonify({"ok": True})


@app.route("/api/presets/<pid>/favorite", methods=["POST"])
def api_presets_favorite(pid):
    body = request.get_json(force=True)
    preset = presets_store.set_favorite(pid, body.get("favorite", True))
    if not preset:
        return jsonify({"error": "unknown preset"}), 404
    return jsonify(preset)


@app.route("/api/presets/<pid>/play", methods=["POST"])
def api_preset_play(pid):
    preset = presets_store.get(pid)
    if not preset:
        return jsonify({"error": "unknown preset"}), 404
    body = request.get_json(force=True, silent=True) or {}
    transition, err = _parse_transition(body)
    if err:
        return jsonify({"error": err}), 400
    warning = None
    playlist = preset.get("playlist") or {}
    uri = playlist.get("uri")
    player = preset.get("player")
    if uri and player:
        if not ma_client.play_media(player, uri, playlist.get("name")):
            warning = ("Music Assistant could not start the playlist "
                       "(not connected?) — lights only")
    elif uri or player:
        warning = ("preset needs both a playlist and a player for "
                   "playback — lights only")
    dev_ids = _preset_device_ids(preset)
    engine.stop()
    effects.stop_all()
    sync_stop()
    sequence_engine.stop()
    show_runner.stop()
    for d in dev_ids:
        with devices_lock:
            dev = devices.get(d)
        if dev:
            udp_send(dev["ip"], cmd_turn(1), timeout=0.5)
    params = dict(preset.get("params") or {})
    # bpm_override lives under params in the preset schema (see
    # presets.py); a top-level key is accepted as a fallback for
    # presets written by hand. The old code read only the top level,
    # so a preset BPM never reached the engine.
    _preset_bpm = params.get("bpm_override")
    if _preset_bpm is None:
        _preset_bpm = preset.get("bpm_override")
    if _preset_bpm is not None:
        params["bpm_override"] = _preset_bpm
    music_sync.start(preset.get("pattern", "pulse"), params, dev_ids,
                     _preset_palette(preset), preset_id=pid,
                     scene_id=preset.get("scene_id"),
                     transition=transition)
    _note_show_started({"preset": pid})
    out = {"ok": True, "preset": pid, "members": len(dev_ids)}
    if warning:
        out["warning"] = warning
    return jsonify(out)


# ----------------------------------------------------------------------------
# Sequences & shows (Sprint 2 — Choreography)
#
# Sequences are timeline documents (one JSON file each in
# data/sequences/); shows are ordered playlists of sequences + songs
# (data/shows.json). Both follow the presets conventions: 400 on a
# validation error, 404 on an unknown id, 201 on create.
# ----------------------------------------------------------------------------

@app.route("/api/sequences", methods=["GET"])
def api_sequences_list():
    tag = request.args.get("tag")
    fav = request.args.get("favorite")
    return jsonify(sequences_store.list(tag=tag, favorite=fav))


@app.route("/api/sequences", methods=["POST"])
def api_sequences_create():
    seq, err = sequences_store.create(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(seq), 201


@app.route("/api/sequences/tags", methods=["GET"])
def api_sequences_tags():
    return jsonify(sequences_store.tags())


@app.route("/api/sequences/<sid>", methods=["GET"])
def api_sequences_get(sid):
    seq = sequences_store.get(sid)
    if not seq:
        return jsonify({"error": "unknown sequence"}), 404
    return jsonify(seq)


@app.route("/api/sequences/<sid>", methods=["PUT"])
def api_sequences_update(sid):
    seq, err = sequences_store.update(sid, request.get_json(force=True))
    if err:
        return jsonify({"error": err}), \
            404 if err and "unknown" in err else 400
    return jsonify(seq)


@app.route("/api/sequences/<sid>", methods=["DELETE"])
def api_sequences_delete(sid):
    if not sequences_store.delete(sid):
        return jsonify({"error": "unknown sequence"}), 404
    return jsonify({"ok": True})


@app.route("/api/sequences/<sid>/favorite", methods=["POST"])
def api_sequences_favorite(sid):
    body = request.get_json(force=True)
    seq = sequences_store.set_favorite(sid, body.get("favorite", True))
    if not seq:
        return jsonify({"error": "unknown sequence"}), 404
    return jsonify(seq)


@app.route("/api/sequences/<sid>/duplicate", methods=["POST"])
def api_sequences_duplicate(sid):
    seq, err = sequences_store.duplicate(sid)
    if err:
        return jsonify({"error": err}), \
            404 if err and "unknown" in err else 400
    return jsonify(seq), 201


@app.route("/api/sequences/<sid>/play", methods=["POST"])
def api_sequences_play(sid):
    seq = sequences_store.get(sid)
    if not seq:
        return jsonify({"error": "unknown sequence"}), 404
    body = request.get_json(force=True, silent=True) or {}
    transition, err = _parse_transition(body)
    if err:
        return jsonify({"error": err}), 400
    engine.stop()
    effects.stop_all()
    music_sync.stop()
    auto_choreographer.stop()
    sync_stop()
    sequence_engine.stop()
    show_runner.stop()
    dev_ids = []
    for track in seq.get("tracks") or []:
        for d in _sequence_device_resolver(track):
            if d not in dev_ids:
                dev_ids.append(d)
    if not dev_ids:
        with devices_lock:
            dev_ids = list(devices.keys())
    # turn the track lights on first so the sequence is visible
    for d in dev_ids:
        with devices_lock:
            dev = devices.get(d)
        if dev:
            udp_send(dev["ip"], cmd_turn(1), timeout=0.5)
    sequence_engine.start(seq, bpm_override=body.get("bpm_override"),
                          transition=transition,
                          loop=bool(body.get("loop", True)))
    _note_show_started({"sequence": sid})
    return jsonify({"ok": True, "sequence": sid, "members": len(dev_ids)})


@app.route("/api/sequences/<sid>/stop", methods=["POST"])
def api_sequences_stop_one(sid):
    # Per-sequence stop (spec: POST /api/sequences/<id>/stop), kept
    # beside the global stop below, which the UI uses. Unknown id
    # is a 404; stopping also stops a running show, as the global
    # stop does, so the show runner cannot restart the sequence.
    if not sequences_store.get(sid):
        return jsonify({"error": "unknown sequence"}), 404
    sequence_engine.stop()
    show_runner.stop()
    _sync_scheduler()
    scheduler.manual_stop()
    _note_show_stopped()
    return jsonify({"ok": True, "sequence": sid})


@app.route("/api/sequences/stop", methods=["POST"])
def api_sequences_stop():
    sequence_engine.stop()
    show_runner.stop()
    _sync_scheduler()
    scheduler.manual_stop()
    _note_show_stopped()
    return jsonify({"ok": True})


@app.route("/api/sequences/status", methods=["GET"])
def api_sequences_status():
    return jsonify(sequence_engine.status())


@app.route("/api/sequences/<sid>/export", methods=["GET"])
def api_sequences_export(sid):
    data = sequences_store.export(sid)
    if data is None:
        return jsonify({"error": "unknown sequence"}), 404
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            pass
    return jsonify(data)


@app.route("/api/sequences/import", methods=["POST"])
def api_sequences_import():
    seq, err = sequences_store.import_data(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(seq), 201


@app.route("/api/sequences/import-url", methods=["POST"])
def api_sequences_import_url():
    body = request.get_json(force=True)
    if not isinstance(body, dict):
        return jsonify({"error": "body must be an object"}), 400
    url = body.get("url")
    if not isinstance(url, str) or not url.strip():
        return jsonify({"error": "url required"}), 400
    seq, err = import_sequence_from_url(
        url.strip(), sequences_store,
        allow_strobe=bool(body.get("allow_strobe", False)))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(seq), 201


@app.route("/api/palettes", methods=["GET"])
def api_palettes():
    """Every named palette (built-ins + Christmas at Hogwarts) as hex.

    The UI populates the Auto-DJ, Spotify Sync and preset palette
    selects from this, so the palette table has one source of truth.
    """
    return jsonify({"palettes": {name: list(hexes)
                                for name, hexes in ALL_PALETTES.items()}})


@app.route("/api/patterns", methods=["GET"])
def api_patterns():
    out = []
    for name in sorted(PATTERN_DEFS):
        info = PATTERN_DEFS.get(name) or {}
        out.append({"name": name,
                    "description": info.get("description", ""),
                    "flashing": bool(info.get("flashing", False)),
                    "beat_driven": bool(info.get("beat_driven", False))})
    return jsonify(out)


@app.route("/api/shows", methods=["GET"])
def api_shows_list():
    tag = request.args.get("tag")
    fav = request.args.get("favorite")
    return jsonify(shows_store.list(tag=tag, favorite=fav))


@app.route("/api/shows", methods=["POST"])
def api_shows_create():
    show, err = shows_store.create(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(show), 201


@app.route("/api/shows/<sid>", methods=["GET"])
def api_shows_get(sid):
    show = shows_store.get(sid)
    if not show:
        return jsonify({"error": "unknown show"}), 404
    return jsonify(show)


@app.route("/api/shows/<sid>", methods=["PUT"])
def api_shows_update(sid):
    show, err = shows_store.update(sid, request.get_json(force=True))
    if err:
        return jsonify({"error": err}), \
            404 if err and "unknown" in err else 400
    return jsonify(show)


@app.route("/api/shows/<sid>", methods=["DELETE"])
def api_shows_delete(sid):
    if not shows_store.delete(sid):
        return jsonify({"error": "unknown show"}), 404
    return jsonify({"ok": True})


def _sync_show_runner():
    """Point the show runner at the current sequence/show stores.

    The runner captures its stores at construction, but the routes
    read the module globals at call time (so tests can rebind the
    stores to a temporary directory). Re-point it before every use
    so a rebound store is never shadowed by the construction-time
    one. Runtime state (the running show) is untouched.
    """
    show_runner._sequences = sequences_store
    show_runner._shows = shows_store


def _show_device_ids(show):
    """Device ids used by a show's sequences (best effort).

    A show item names its sequence by ``sequence_id`` (or
    ``sequence``, or a bare id string); items in any other shape
    contribute nothing rather than failing the start.
    """
    dev_ids = []
    for item in show.get("items") or []:
        seq_id = None
        if isinstance(item, str):
            seq_id = item
        elif isinstance(item, dict):
            seq_id = item.get("sequence_id") or item.get("sequence")
        if not seq_id:
            continue
        seq = sequences_store.get(seq_id)
        if not seq:
            continue
        for track in seq.get("tracks") or []:
            for d in _sequence_device_resolver(track):
                if d not in dev_ids:
                    dev_ids.append(d)
    return dev_ids


@app.route("/api/shows/<sid>/start", methods=["POST"])
def api_shows_start(sid):
    show = shows_store.get(sid)
    if not show:
        return jsonify({"error": "unknown show"}), 404
    body = request.get_json(force=True, silent=True) or {}
    transition, err = _parse_transition(body)
    if err:
        return jsonify({"error": err}), 400
    engine.stop()
    effects.stop_all()
    music_sync.stop()
    auto_choreographer.stop()
    sync_stop()
    sequence_engine.stop()
    show_runner.stop()
    for d in _show_device_ids(show):
        with devices_lock:
            dev = devices.get(d)
        if dev:
            udp_send(dev["ip"], cmd_turn(1), timeout=0.5)
    try:
        _sync_show_runner()
        show_runner.start(sid, transition=transition)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    _note_show_started({"show": sid})
    return jsonify({"ok": True, "show": sid})


@app.route("/api/shows/<sid>/stop", methods=["POST"])
def api_shows_stop_one(sid):
    _sync_show_runner()
    show_runner.stop()
    sequence_engine.stop()
    _sync_scheduler()
    scheduler.manual_stop()
    _note_show_stopped()
    return jsonify({"ok": True})


@app.route("/api/shows/stop", methods=["POST"])
def api_shows_stop():
    _sync_show_runner()
    show_runner.stop()
    sequence_engine.stop()
    _sync_scheduler()
    scheduler.manual_stop()
    _note_show_stopped()
    return jsonify({"ok": True})


@app.route("/api/shows/<sid>/status", methods=["GET"])
def api_shows_status_one(sid):
    _sync_show_runner()
    st = show_runner.status()
    if st.get("show_id") == sid:
        return jsonify(st)
    show = shows_store.get(sid)
    if not show:
        return jsonify({"error": "unknown show"}), 404
    return jsonify({"running": False, "show_id": sid,
                    "name": show.get("name")})


@app.route("/api/shows/status", methods=["GET"])
def api_shows_status():
    _sync_show_runner()
    return jsonify(show_runner.status())


# ----------------------------------------------------------------------------
# Schedule & show state (Sprint 3 — "The show runs itself")
#
# /api/schedule is entries CRUD (400 on a validation error, 404 on
# an unknown id, 201 on create) plus /next, /enable and /disable.
# /api/show-state reads and sets the attract / show / off machine
# (400 on an illegal transition). The scheduler thread starts in
# __main__ only — tests drive tick() directly.
# ----------------------------------------------------------------------------

@app.route("/api/schedule", methods=["GET"])
def api_schedule_list():
    _sync_scheduler()
    return jsonify(schedule_store.to_dict())


@app.route("/api/schedule", methods=["POST"])
def api_schedule_create():
    _sync_scheduler()
    entry, err = schedule_store.create_entry(request.get_json(force=True))
    if err:
        return jsonify({"error": err}), 400
    return jsonify(entry), 201


@app.route("/api/schedule/next", methods=["GET"])
def api_schedule_next():
    _sync_scheduler()
    nxt = scheduler.next_run()
    ns = scheduler.next_start()
    nstop = scheduler.next_stop()
    # Top-level next_start/next_stop/entry_name are what the UI
    # displays; "next" keeps the single next-event shape.
    return jsonify({"next": nxt,
                    "next_start": ns["at"] if ns else None,
                    "next_stop": nstop["at"] if nstop else None,
                    "entry_name": (ns or nstop or {}).get("entry_name"),
                    "entry_id": (ns or nstop or {}).get("entry_id"),
                    "disarmed": bool(schedule_store.disarmed),
                    "manual_hold_until": schedule_store.manual_hold_until})


@app.route("/api/schedule/<eid>", methods=["GET"])
def api_schedule_get(eid):
    entry = schedule_store.get_entry(eid)
    if not entry:
        return jsonify({"error": "unknown schedule entry"}), 404
    return jsonify(entry)


@app.route("/api/schedule/<eid>", methods=["PUT"])
def api_schedule_update(eid):
    entry, err = schedule_store.update_entry(eid,
                                             request.get_json(force=True))
    if err:
        return jsonify({"error": err}), \
            404 if err == "unknown entry" else 400
    return jsonify(entry)


@app.route("/api/schedule/<eid>", methods=["DELETE"])
def api_schedule_delete(eid):
    if not schedule_store.delete_entry(eid):
        return jsonify({"error": "unknown schedule entry"}), 404
    return jsonify({"ok": True})


@app.route("/api/schedule/enable", methods=["POST"])
def api_schedule_enable():
    _sync_scheduler()
    scheduler.enable()
    return jsonify({"ok": True, "disarmed": False,
                    "manual_hold_until": None})


@app.route("/api/schedule/disable", methods=["POST"])
def api_schedule_disable():
    _sync_scheduler()
    scheduler.disable()
    return jsonify({"ok": True, "disarmed": True})


@app.route("/api/show-state", methods=["GET"])
def api_show_state():
    return jsonify(show_state.status())


@app.route("/api/show-state", methods=["POST"])
def api_show_state_set():
    body = request.get_json(force=True, silent=True) or {}
    state = body.get("state")
    if not isinstance(state, str) or not state:
        return jsonify(
            {"error": "state required (off, attract or show)"}), 400
    try:
        show_state.set_state(state)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(show_state.status())


if __name__ == "__main__":
    print("Scanning LAN for Govee devices...")
    refresh_devices()
    manual = _load_manual_devices()
    if manual:
        print(f"Restored {len(manual)} manually-added device(s).")
    print(f"Found {len(devices)} device(s):")
    for d in devices.values():
        print(f"  - {d['name']} ({d['model']}) at {d['ip']}")
    if not devices:
        print("  (none — enable LAN Control in the Govee Home app, then POST /api/devices/rescan)")
    # Music Assistant: no-op unless MA_URL + MA_TOKEN are set; the
    # client reconnects in the background and never blocks startup.
    ma_client.start()
    if ma_client.configured:
        print("Music Assistant: connecting to %s" % _ma_cfg["url"])
    # Scheduler: no-op with no entries configured. A daemon thread
    # ticking every 30 s; stopped on shutdown via atexit.
    scheduler.start()
    atexit.register(scheduler.stop)
    app.run(host="0.0.0.0", port=8055, threaded=True)
