/* Per-light pattern renderer — a JavaScript port of segments.render().
 *
 * The bridge streams the real frames; the web UI uses this copy to
 * animate its pixel strips in step with the lights (same maths, same
 * rounding, same hash), so what you see on screen is what the string
 * is doing. tests/test_segments_js_parity.py keeps the two in sync.
 */
(function (root) {
  "use strict";

  const DEFAULTS = {
    colors: ["#ff2020", "#20ff40", "#ffffff"], bg: "#000000",
    speed: 4, size: 2, gap: 2, tail: 1, reverse: false, bounce: false
  };

  function c8(v) { v = Math.trunc(Number(v) || 0); return v < 0 ? 0 : v > 255 ? 255 : v; }
  function parseColor(c, def) {
    def = def || [255, 255, 255];
    if (typeof c === "string") {
      let s = c.trim().replace(/^#/, "");
      if (s.length === 3) s = s.split("").map(function (ch) { return ch + ch; }).join("");
      if (s.length === 6 && /^[0-9a-fA-F]{6}$/.test(s)) {
        const n = parseInt(s, 16);
        return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
      }
      return def;
    }
    if (Array.isArray(c) && c.length === 3) return c.map(c8);
    return def;
  }
  function toHex(c) { return "#" + c.map(function (v) { return c8(v).toString(16).padStart(2, "0"); }).join(""); }
  function rnd(x) { return x >= 0 ? Math.floor(x + 0.5) : -Math.floor(-x + 0.5); }
  function pmod(a, m) { const r = a % m; return (r !== 0 && (r < 0) !== (m < 0)) ? r + m : r; }
  function mix(a, b, f) {
    f = f < 0 ? 0 : f > 1 ? 1 : f;
    return [rnd(a[0] + (b[0] - a[0]) * f), rnd(a[1] + (b[1] - a[1]) * f), rnd(a[2] + (b[2] - a[2]) * f)];
  }
  function hue(h) {
    // colorsys.hsv_to_rgb(h, 1, 1)
    h = pmod(h, 360) / 360;
    const i = Math.trunc(h * 6), f = h * 6 - i, q = 1 - f, t = 1 - (1 - f);  // colorsys float order
    let r, g, b;
    switch (pmod(i, 6)) {
      case 0: r = 1; g = t; b = 0; break;
      case 1: r = q; g = 1; b = 0; break;
      case 2: r = 0; g = 1; b = t; break;
      case 3: r = 0; g = q; b = 1; break;
      case 4: r = t; g = 0; b = 1; break;
      default: r = 1; g = 0; b = q;
    }
    return [rnd(r * 255), rnd(g * 255), rnd(b * 255)];
  }
  function hash(n) {
    let x = Math.imul(n | 0, 0x9E3779B1) >>> 0;
    x = (x ^ (x >>> 15)) >>> 0;
    x = Math.imul(x, 0x85EBCA77) >>> 0;
    x = (x ^ (x >>> 13)) >>> 0;
    return x / 4294967296;
  }

  function normalise(params) {
    const p = Object.assign({}, DEFAULTS, params || {});
    let cols = Array.isArray(p.colors) && p.colors.length ? p.colors : DEFAULTS.colors;
    p.colors = cols.slice(0, 8).map(function (c) { return parseColor(c); });
    p.bg = parseColor(p.bg, [0, 0, 0]);
    function num(k, lo, hi, isInt) {
      let v = Number(p[k]);
      if (!isFinite(v)) v = DEFAULTS[k];
      if (isInt) v = Math.trunc(v);
      return Math.max(lo, Math.min(hi, v));
    }
    p.speed = num("speed", 0, 60); p.size = num("size", 1, 255, true);
    p.gap = num("gap", 0, 255, true); p.tail = num("tail", 0, 255, true);
    p.reverse = !!p.reverse; p.bounce = !!p.bounce;
    if (Array.isArray(p.pixels)) p.pixels = p.pixels.slice(0, 255).map(function (c) { return parseColor(c, [0, 0, 0]); });
    else delete p.pixels;
    return p;
  }

  function render(effect, n, t, p) {
    n = Math.max(0, n | 0);
    if (!n) return [];
    const cols = p.colors, nc = cols.length, bg = p.bg, speed = p.speed;
    const out = new Array(n).fill(bg);
    const idx = function (i) { return p.reverse ? n - 1 - i : i; };
    let i;
    switch (effect) {
      case "static": {
        const pix = p.pixels || [];
        for (i = 0; i < n; i++) out[i] = i < pix.length ? pix[i] : bg;
        return out;
      }
      case "solid": return out.fill(cols[0]);
      case "gradient": {
        if (nc === 1) return out.fill(cols[0]);
        for (i = 0; i < n; i++) {
          const k = idx(i);
          if (speed <= 0) {
            const u = n > 1 ? k / (n - 1) : 0, x = u * (nc - 1);
            const j = Math.min(Math.trunc(x), nc - 2);
            out[i] = mix(cols[j], cols[j + 1], x - j);
          } else {
            const u = pmod((k - t * speed) / n, 1), x = u * nc;
            const j = Math.trunc(x) % nc;
            out[i] = mix(cols[j], cols[(j + 1) % nc], x - Math.trunc(x));
          }
        }
        return out;
      }
      case "chase": {
        const size = p.size, gap = p.gap, tail = Math.min(p.tail, gap), period = size + gap;
        const o = Math.trunc(t * speed);
        for (i = 0; i < n; i++) {
          const rel = idx(i) - o, j = pmod(rel, period), b = Math.floor(rel / period);
          if (j < size) out[i] = cols[pmod(b, nc)];
          else if (tail && j >= period - tail) out[i] = mix(bg, cols[pmod(b + 1, nc)], (j - (period - tail) + 1) / (tail + 1));
        }
        return out;
      }
      case "comet": {
        const tail = Math.max(1, p.size), step = Math.trunc(t * speed);
        let head, lap, forward = true;
        const bounce = p.bounce && n > 1;
        if (bounce) {
          const span = 2 * (n - 1), ph = step % span;
          forward = ph < n - 1; head = forward ? ph : span - ph; lap = Math.floor(step / span);
        } else { head = step % n; lap = Math.floor(step / n); }
        const c = cols[pmod(lap, nc)];
        for (i = 0; i < n; i++) {
          const k = idx(i);
          const d = bounce ? (forward ? head - k : k - head) : pmod(head - k, n);
          if (d >= 0 && d < tail) { const f = 1 - d / tail; out[i] = mix(bg, c, f * f); }
        }
        return out;
      }
      case "theater": {
        const sp = p.gap + 1, step = Math.trunc(t * speed);
        for (i = 0; i < n; i++) {
          const rel = idx(i) - step;
          if (pmod(rel, sp) === 0) out[i] = cols[pmod(Math.floor(rel / sp), nc)];
        }
        return out;
      }
      case "wipe": {
        const step = Math.trunc(t * speed), cycle = Math.floor(step / n), fill = step % n;
        let cur = cols[pmod(cycle, nc)], prev = cols[pmod(cycle - 1, nc)];
        if (nc === 1) { prev = cycle % 2 === 0 ? bg : cols[0]; cur = cycle % 2 === 0 ? cols[0] : bg; }
        for (i = 0; i < n; i++) out[i] = idx(i) <= fill ? cur : prev;
        return out;
      }
      case "alternate": {
        const phase = Math.trunc(t * speed), pal = nc > 1 ? cols : [cols[0], bg];
        for (i = 0; i < n; i++) out[i] = pal[(Math.floor(idx(i) / p.size) + phase) % pal.length];
        return out;
      }
      case "rainbow":
        for (i = 0; i < n; i++) out[i] = hue(idx(i) * 360 / n - t * speed * 30);
        return out;
      case "twinkle": {
        const rate = Math.max(speed, 0.05) * 0.25;
        for (i = 0; i < n; i++) {
          const cyc = t * rate + hash(i + 1), slot = Math.trunc(cyc), f = cyc - slot;
          if (hash(i * 7919 + slot * 104729 + 17) < 0.45) {
            const c = cols[Math.trunc(hash(i * 31 + slot * 977 + 5) * nc) % nc];
            out[i] = mix(bg, c, 1 - Math.abs(2 * f - 1));
          }
        }
        return out;
      }
      case "breathe": {
        const period = 4 / Math.max(speed, 0.05) * 4, cyc = t / period, k = Math.trunc(cyc), f = cyc - k;
        return out.fill(mix(bg, cols[k % nc], 0.15 + 0.85 * (1 - Math.abs(2 * f - 1))));
      }
      default: return out.fill(cols[0]);
    }
  }

  const api = { render: render, normalise: normalise, parseColor: parseColor, toHex: toHex, hue: hue, DEFAULTS: DEFAULTS };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SegFX = api;
})(this);
