"""Per-light ("segment") control for multi-light Govee fixtures.

Ground lights (8 pucks on one controller), spotlight kits (4 heads),
Permanent Outdoor Lights Pro (up to 120 pucks) and RGBIC strips are a
single LAN device to the documented Govee API: ``colorwc`` paints the
whole fixture one colour. This module adds the per-light path on top
of the undocumented ``razer`` (DreamView) LAN command — see
``docs/segment-control-spike.md`` §3 for the protocol research and its
caveats. It is opt-in per device: nothing here touches a light until
the owner has told the bridge how many lights the fixture has
(Settings → Devices), and "Identify" lets them check the count and
the direction on the real light before relying on it.

Pieces, each testable without hardware:

* ``razer_frame`` / ``cmd_razer`` — the byte framing.
* ``render`` — pure pattern renderer: ``(effect, n, t, params)`` ->
  ``[(r, g, b)] * n``. The web UI carries a JavaScript port of the same
  maths so its pixel strips animate in step with the light.
* ``SegmentConfigStore`` — per-device light count / kind / direction.
* ``SegmentEngine`` — streams frames to armed devices, one thread per
  run. A run can drive several fixtures as one chained string, so a
  chase can travel from the spotlights into the ground lights.

Hand-off rule (same as every other engine in the bridge): last writer
wins. Anything that sends a whole-device colour calls
``SegmentEngine.release(device_id)`` first, which drops the device out
of its run and disarms the segment channel so the ``colorwc`` lands.
"""

import base64
import colorsys
import json
import os
import socket
import threading
import time

# ----------------------------------------------------------------------------
# Fixture kinds
# ----------------------------------------------------------------------------

MAX_SEGMENTS = 255     # nbSeg is one byte in the razer frame

KINDS = {
    "ground":    {"label": "Ground lights",            "default": 8,   "max": 32},
    "spot":      {"label": "Spotlights",               "default": 4,   "max": 16},
    "permanent": {"label": "Permanent lights",         "default": 120, "max": MAX_SEGMENTS},
    "string":    {"label": "String / curtain lights",  "default": 30,  "max": MAX_SEGMENTS},
    "strip":     {"label": "LED strip",                "default": 15,  "max": MAX_SEGMENTS},
    "custom":    {"label": "Other multi-light fixture", "default": 10, "max": MAX_SEGMENTS},
}

# Model hints only pre-select a kind in the UI; the owner always
# confirms the count. Unknown models are never assumed segment-capable.
MODEL_HINTS = {
    "H706A": "permanent", "H706B": "permanent", "H706C": "permanent",
    "H705A": "permanent", "H705B": "permanent", "H705C": "permanent",
    "H618A": "strip", "H619D": "strip",
}


def model_hint(model):
    return MODEL_HINTS.get(str(model or "").upper())


# ----------------------------------------------------------------------------
# razer framing
# ----------------------------------------------------------------------------

OP_COLORS = 0xB0
OP_ARM = 0xB1


def razer_frame(opcode, payload):
    """``BB len_hi len_lo opcode payload... xor`` (len = payload only)."""
    payload = bytes(payload)
    head = bytes([0xBB, (len(payload) >> 8) & 0xFF, len(payload) & 0xFF,
                  opcode & 0xFF])
    body = head + payload
    x = 0
    for b in body:
        x ^= b
    return body + bytes([x])


def arm_frame(on=True):
    return razer_frame(OP_ARM, [1 if on else 0])


def colors_frame(colors, gradient=False):
    colors = list(colors)[:MAX_SEGMENTS]
    payload = [1 if gradient else 0, len(colors)]
    for r, g, b in colors:
        payload += [_c8(r), _c8(g), _c8(b)]
    return razer_frame(OP_COLORS, payload)


def cmd_razer(frame):
    return {"msg": {"cmd": "razer",
                    "data": {"pt": base64.b64encode(frame).decode("ascii")}}}


def _c8(v):
    return max(0, min(255, int(v)))


# ----------------------------------------------------------------------------
# Colour helpers
# ----------------------------------------------------------------------------

def parse_color(c, default=(255, 255, 255)):
    """'#rrggbb' | [r,g,b] | (r,g,b) -> (r, g, b); bad input -> default."""
    if isinstance(c, str):
        s = c.strip().lstrip("#")
        if len(s) == 3:
            s = "".join(ch * 2 for ch in s)
        if len(s) == 6:
            try:
                n = int(s, 16)
                return ((n >> 16) & 255, (n >> 8) & 255, n & 255)
            except ValueError:
                return default
        return default
    if isinstance(c, (list, tuple)) and len(c) == 3:
        try:
            return tuple(_c8(v) for v in c)
        except (TypeError, ValueError):
            return default
    return default


def to_hex(c):
    return "#%02x%02x%02x" % tuple(_c8(v) for v in c)


def _round(x):
    # Same rounding as the JS port (Math.floor(x + 0.5)).
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


def _mix(a, b, f):
    f = 0.0 if f < 0 else 1.0 if f > 1 else f
    return tuple(_round(a[i] + (b[i] - a[i]) * f) for i in range(3))


def _hue(h):
    """Hue in degrees -> fully saturated RGB (matches the JS port)."""
    r, g, b = colorsys.hsv_to_rgb((h % 360) / 360.0, 1.0, 1.0)
    return (_round(r * 255), _round(g * 255), _round(b * 255))


def _hash(n):
    """32-bit integer hash -> [0, 1). Mirrored bit-for-bit in JS."""
    x = (int(n) * 0x9E3779B1) & 0xFFFFFFFF
    x ^= x >> 15
    x = (x * 0x85EBCA77) & 0xFFFFFFFF
    x ^= x >> 13
    return x / 4294967296.0


# ----------------------------------------------------------------------------
# Effects
# ----------------------------------------------------------------------------

EFFECTS = {
    "solid":     {"label": "Solid",     "description": "Every light one colour."},
    "gradient":  {"label": "Gradient",  "description": "Colours blend along the string; speed > 0 makes it flow."},
    "chase":     {"label": "Chase",     "description": "Blocks of colour run along the string with a gap between them."},
    "comet":     {"label": "Comet",     "description": "A bright head with a fading tail; can bounce end to end."},
    "theater":   {"label": "Marquee",   "description": "Theatre-marquee crawl: every Nth light lit, stepping along."},
    "wipe":      {"label": "Colour wipe", "description": "Lights fill one by one with each colour in turn."},
    "alternate": {"label": "Alternate", "description": "Groups of lights swap colours on the beat of the speed."},
    "rainbow":   {"label": "Rainbow",   "description": "A moving rainbow spread across the string."},
    "twinkle":   {"label": "Twinkle",   "description": "Random lights gently fade in and out over the background."},
    "breathe":   {"label": "Breathe",   "description": "The whole string slowly breathes through the colours."},
    "static":    {"label": "Painted",   "description": "Each light holds the colour you painted on it."},
}

DEFAULT_PARAMS = {
    "colors": ["#ff2020", "#20ff40", "#ffffff"],
    "bg": "#000000",
    "speed": 4.0,      # lights per second (motion effects) / steps per second
    "size": 2,         # lit block length / comet tail / alternate group
    "gap": 2,          # dark lights between blocks / marquee spacing
    "tail": 1,         # fading lights behind each chase block
    "reverse": False,  # run the other way along the string
    "bounce": False,   # comet only: ping-pong instead of wrapping
}


def normalise_params(params):
    """Clamp user params into a safe, fully-populated dict."""
    p = dict(DEFAULT_PARAMS)
    p.update({k: v for k, v in (params or {}).items() if k in DEFAULT_PARAMS
              or k == "pixels"})
    cols = p.get("colors")
    if not isinstance(cols, list) or not cols:
        cols = DEFAULT_PARAMS["colors"]
    p["colors"] = [parse_color(c) for c in cols[:8]]
    p["bg"] = parse_color(p.get("bg"), (0, 0, 0))

    def num(key, lo, hi, cast=float):
        try:
            v = cast(p.get(key))
        except (TypeError, ValueError):
            v = cast(DEFAULT_PARAMS[key])
        return max(lo, min(hi, v))

    p["speed"] = num("speed", 0.0, 60.0)
    p["size"] = num("size", 1, MAX_SEGMENTS, int)
    p["gap"] = num("gap", 0, MAX_SEGMENTS, int)
    p["tail"] = num("tail", 0, MAX_SEGMENTS, int)
    p["reverse"] = bool(p.get("reverse"))
    p["bounce"] = bool(p.get("bounce"))
    pix = p.get("pixels")
    if isinstance(pix, list):
        p["pixels"] = [parse_color(c, (0, 0, 0)) for c in pix[:MAX_SEGMENTS]]
    else:
        p.pop("pixels", None)
    return p


def public_params(p):
    """Normalised params back to JSON-friendly hex form."""
    out = dict(p)
    out["colors"] = [to_hex(c) for c in p["colors"]]
    out["bg"] = to_hex(p["bg"])
    if "pixels" in p:
        out["pixels"] = [to_hex(c) for c in p["pixels"]]
    return out


def render(effect, n, t, params):
    """One frame: list of n (r, g, b). ``params`` must be normalised."""
    n = max(0, int(n))
    if n == 0:
        return []
    p = params
    cols = p["colors"]
    nc = len(cols)
    bg = p["bg"]
    speed = p["speed"]
    out = [bg] * n

    def idx(i):
        return n - 1 - i if p["reverse"] else i

    if effect == "static":
        pix = p.get("pixels") or []
        return [pix[i] if i < len(pix) else bg for i in range(n)]

    if effect == "solid":
        return [cols[0]] * n

    if effect == "gradient":
        if nc == 1:
            return [cols[0]] * n
        res = []
        for i in range(n):
            k = idx(i)
            if speed <= 0:
                u = k / (n - 1) if n > 1 else 0.0
                x = u * (nc - 1)
                j = min(int(x), nc - 2)
                res.append(_mix(cols[j], cols[j + 1], x - j))
            else:
                u = ((k - t * speed) / n) % 1.0
                x = u * nc
                j = int(x) % nc
                res.append(_mix(cols[j], cols[(j + 1) % nc], x - int(x)))
        return res

    if effect == "chase":
        size, gap = p["size"], p["gap"]
        tail = min(p["tail"], gap)
        period = size + gap
        o = int(t * speed)
        for i in range(n):
            k = idx(i)
            rel = k - o
            j = rel % period
            b = rel // period
            if j < size:
                out[i] = cols[b % nc]
            elif tail and j >= period - tail:
                f = (j - (period - tail) + 1) / (tail + 1.0)
                out[i] = _mix(bg, cols[(b + 1) % nc], f)
        return out

    if effect == "comet":
        tail = max(1, p["size"])
        step = int(t * speed)
        if p["bounce"] and n > 1:
            span = 2 * (n - 1)
            ph = step % span
            forward = ph < n - 1
            head = ph if forward else span - ph
            lap = step // span
        else:
            forward = True
            head = step % n
            lap = step // n
        c = cols[lap % nc]
        for i in range(n):
            k = idx(i)
            if p["bounce"] and n > 1:
                d = head - k if forward else k - head
            else:
                d = (head - k) % n
            if 0 <= d < tail:
                f = 1.0 - d / float(tail)
                out[i] = _mix(bg, c, f * f)
        return out

    if effect == "theater":
        spacing = p["gap"] + 1
        step = int(t * speed)
        for i in range(n):
            k = idx(i)
            rel = k - step
            if rel % spacing == 0:
                out[i] = cols[(rel // spacing) % nc]
        return out

    if effect == "wipe":
        step = int(t * speed)
        cycle, fill = step // n, step % n
        cur, prev = cols[cycle % nc], cols[(cycle - 1) % nc]
        if nc == 1:
            prev = bg if cycle % 2 == 0 else cols[0]
            cur = cols[0] if cycle % 2 == 0 else bg
        for i in range(n):
            out[i] = cur if idx(i) <= fill else prev
        return out

    if effect == "alternate":
        size = p["size"]
        phase = int(t * speed)
        palette = cols if nc > 1 else [cols[0], bg]
        m = len(palette)
        for i in range(n):
            out[i] = palette[(idx(i) // size + phase) % m]
        return out

    if effect == "rainbow":
        return [_hue(idx(i) * 360.0 / n - t * speed * 30.0) for i in range(n)]

    if effect == "twinkle":
        rate = max(speed, 0.05) * 0.25
        for i in range(n):
            cyc = t * rate + _hash(i + 1)
            slot = int(cyc)
            f = cyc - slot
            if _hash(i * 7919 + slot * 104729 + 17) < 0.45:
                c = cols[int(_hash(i * 31 + slot * 977 + 5) * nc) % nc]
                tri = 1.0 - abs(2.0 * f - 1.0)
                out[i] = _mix(bg, c, tri)
        return out

    if effect == "breathe":
        period = 4.0 / max(speed, 0.05) * 4.0
        cyc = t / period
        k = int(cyc)
        f = cyc - k
        lvl = 0.15 + 0.85 * (1.0 - abs(2.0 * f - 1.0))
        return [_mix(bg, cols[k % nc], lvl)] * n

    return [cols[0]] * n


# ----------------------------------------------------------------------------
# Config store
# ----------------------------------------------------------------------------

class SegmentConfigStore:
    """data/segments.json: {device_id: {kind, count, reverse, gradient}}."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._data = {}
        self._load()

    def _load(self):
        try:
            with open(self.path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._data = {k: v for k, v in data.items()
                              if isinstance(v, dict)}
        except (OSError, ValueError):
            self._data = {}

    def _save(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self._data, f, indent=2)
        os.replace(tmp, self.path)

    def all(self):
        with self._lock:
            return {k: dict(v) for k, v in self._data.items()}

    def get(self, device_id):
        with self._lock:
            v = self._data.get(device_id)
            return dict(v) if v else None

    @staticmethod
    def validate(body):
        if not isinstance(body, dict):
            return None, "body must be an object"
        kind = body.get("kind") or "custom"
        if kind not in KINDS:
            return None, "unknown kind %r" % kind
        try:
            count = int(body.get("count", KINDS[kind]["default"]))
        except (TypeError, ValueError):
            return None, "count must be a number"
        if count < 2 or count > KINDS[kind]["max"]:
            return None, "count must be 2-%d for %s" % (
                KINDS[kind]["max"], KINDS[kind]["label"].lower())
        return {"kind": kind, "count": count,
                "reverse": bool(body.get("reverse", False)),
                "gradient": bool(body.get("gradient", False))}, None

    def set(self, device_id, body):
        cfg, err = self.validate(body)
        if err:
            return None, err
        with self._lock:
            self._data[device_id] = cfg
            self._save()
        return dict(cfg), None

    def delete(self, device_id):
        with self._lock:
            existed = self._data.pop(device_id, None) is not None
            if existed:
                self._save()
        return existed


# ----------------------------------------------------------------------------
# Transport + engine
# ----------------------------------------------------------------------------

class RazerTransport:
    """Fire-and-forget razer datagrams on one persistent socket."""

    def __init__(self, port=4003):
        self.port = port
        self._sock = None
        self._lock = threading.Lock()

    def _send(self, ip, frame):
        data = json.dumps(cmd_razer(frame)).encode("utf-8")
        with self._lock:
            if self._sock is None:
                self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                self._sock.sendto(data, (ip, self.port))
            except OSError:
                pass

    def arm(self, ip, on=True):
        self._send(ip, arm_frame(on))

    def frame(self, ip, colors, gradient=False):
        self._send(ip, colors_frame(colors, gradient))


class SegmentEngine:
    """Streams per-light frames to armed fixtures.

    ``resolve(device_id)`` -> ip or None (device gone).
    ``config(device_id)`` -> the stored segment config or None.
    """

    REARM_EVERY = 3.0      # s — some firmwares drop the channel on their own
    FPS = 20.0
    STATIC_FPS = 1.0       # painted frames are re-sent as a keep-alive

    def __init__(self, transport, resolve, config, clock=time.monotonic,
                 wall=time.time, start_threads=True):
        self.transport = transport
        self.resolve = resolve
        self.config = config
        self.clock = clock
        self.wall = wall
        self.start_threads = start_threads
        self._lock = threading.Lock()
        self._runs = {}         # run_id -> run dict
        self._by_dev = {}       # device_id -> run_id
        self._seq = 0

    # -- public ----------------------------------------------------------
    def play(self, device_ids, effect, params=None, chain=False):
        """Start ``effect`` on the devices. Returns (status, error)."""
        if effect not in EFFECTS:
            return None, "unknown effect %r" % effect
        devs = []
        for d in device_ids or []:
            cfg = self.config(d)
            if not cfg:
                return None, "%s has no light layout set up" % d
            if self.resolve(d) is None:
                return None, "unknown device %s" % d
            if d not in [x[0] for x in devs]:
                devs.append((d, cfg))
        if not devs:
            return None, "no devices"
        p = normalise_params(params)
        for d, _ in devs:
            self.release(d, disarm=False)
        with self._lock:
            self._seq += 1
            run_id = "r%d" % self._seq
            run = {"id": run_id, "effect": effect, "params": p,
                   "chain": bool(chain) and len(devs) > 1,
                   "devices": [d for d, _ in devs],
                   "t0": self.clock(), "started_at": self.wall(),
                   "stop": threading.Event(), "last": {},
                   "armed_at": {}}
            self._runs[run_id] = run
            for d, _ in devs:
                self._by_dev[d] = run_id
        self._arm_all(run)
        self._tick(run)
        if self.start_threads:
            threading.Thread(target=self._loop, args=(run,),
                             daemon=True).start()
        return self.status(), None

    def paint(self, device_id, pixels):
        return self.play([device_id], "static", {"pixels": pixels})

    def release(self, device_id, disarm=True):
        """Drop a device from whatever run drives it (no-op if none)."""
        if device_id not in self._by_dev:   # fast path for engines' hot loop
            return False
        with self._lock:
            run_id = self._by_dev.pop(device_id, None)
            run = self._runs.get(run_id)
            if run:
                run["devices"] = [d for d in run["devices"] if d != device_id]
                if not run["devices"]:
                    run["stop"].set()
                    self._runs.pop(run_id, None)
        if run and disarm:
            ip = self.resolve(device_id)
            if ip:
                self.transport.arm(ip, False)
        return bool(run)

    def stop(self, device_ids=None):
        ids = list(self._by_dev) if device_ids is None else list(device_ids)
        for d in ids:
            self.release(d)

    def stop_all(self):
        self.stop(None)

    def active(self, device_id):
        return device_id in self._by_dev

    def status(self):
        with self._lock:
            out = {}
            for run in self._runs.values():
                for d in run["devices"]:
                    out[d] = {"run": run["id"], "effect": run["effect"],
                              "params": public_params(run["params"]),
                              "chain": run["chain"],
                              "devices": list(run["devices"]),
                              "started_at": run["started_at"]}
            return out

    @property
    def last_frame(self):
        """{device_id: (r, g, b)} — average colour, for the layout preview."""
        out = {}
        with self._lock:
            runs = list(self._runs.values())
        for run in runs:
            for d, cols in list(run["last"].items()):
                if cols:
                    out[d] = tuple(sum(c[i] for c in cols) // len(cols)
                                   for i in range(3))
        return out

    # -- internals -------------------------------------------------------
    def _arm_all(self, run):
        now = self.clock()
        for d in list(run["devices"]):
            ip = self.resolve(d)
            if ip:
                self.transport.arm(ip, True)
                run["armed_at"][d] = now

    def frames_for(self, run, t):
        """{device_id: [rgb...]} for the run at time t (oriented per device)."""
        devs = [(d, self.config(d)) for d in list(run["devices"])]
        devs = [(d, c) for d, c in devs if c]
        out = {}
        if run["chain"]:
            total = sum(c["count"] for _, c in devs)
            frame = render(run["effect"], total, t, run["params"])
            pos = 0
            for d, c in devs:
                out[d] = frame[pos:pos + c["count"]]
                pos += c["count"]
        else:
            for d, c in devs:
                out[d] = render(run["effect"], c["count"], t, run["params"])
        for d, c in devs:
            if c.get("reverse"):
                out[d] = list(reversed(out[d]))
        return out

    def _tick(self, run):
        t = self.clock() - run["t0"]
        frames = self.frames_for(run, t)
        now = self.clock()
        for d, cols in frames.items():
            ip = self.resolve(d)
            if not ip:
                continue
            if now - run["armed_at"].get(d, 0) >= self.REARM_EVERY:
                self.transport.arm(ip, True)
                run["armed_at"][d] = now
            cfg = self.config(d) or {}
            self.transport.frame(ip, cols, gradient=cfg.get("gradient", False))
            run["last"][d] = cols

    def _loop(self, run):
        static = run["effect"] in ("static", "solid") or (
            run["effect"] == "gradient" and run["params"]["speed"] <= 0)
        period = 1.0 / (self.STATIC_FPS if static else self.FPS)
        while not run["stop"].wait(period):
            try:
                self._tick(run)
            except Exception:
                pass
