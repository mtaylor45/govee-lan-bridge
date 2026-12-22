/* The house at the top of Lights, lit by the colours the fixtures are showing.
   LWHouse(canvas) returns draw({roof, ground, spots, windows}) for the drawn house, or
   draw({photo, marks}) for the owner's own photo. Colours are [r,g,b], or null when unlit.
   No dependencies. Always drawn on the dark stage, in every theme. */
(function (global) {
  "use strict";
  const PLANES = [
    ["#1a2230", "M96 252V166L150 128L204 166V252Z"], ["#202a3a", "M190 252V118L300 44L410 118V252Z"],
    ["#1a2230", "M396 252V158H508V252Z"], ["#131a26", "M384 158L404 124H500L520 158Z"], ["#131a26", "M212 196H388V204H212Z"]];
  const WINDOWS = [[236, 136, 28, 40], [286, 136, 28, 40], [336, 136, 28, 40], [286, 82, 28, 28], [232, 212, 30, 40], [338, 212, 30, 40], [134, 178, 32, 38], [418, 178, 28, 34], [462, 178, 28, 34]];
  const ROOF = [[[92, 170], [150, 128]], [[150, 128], [196, 161]], [[186, 121], [300, 44]], [[300, 44], [414, 121]], [[414, 158], [520, 158]]];
  const SPOTS = [218, 276, 332, 384];
  const rgba = (c, a) => "rgba(" + c[0] + "," + c[1] + "," + c[2] + "," + a + ")";
  const pale = (c) => "rgb(" + c.map((v) => Math.round(v + (255 - v) * 0.35)).join(",") + ")";
  const lit = (c) => c && c[0] + c[1] + c[2] > 24;
  function thin(list, max) {
    return list.length <= max ? list : Array.from({ length: max }, (_, i) => list[Math.floor((i + 0.5) * list.length / max)]);
  }
  function along(n) {
    const len = ROOF.map(([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1])), total = len.reduce((x, y) => x + y, 0);
    return Array.from({ length: n }, (_, k) => {
      let d = (k + 0.5) / n * total;
      for (let j = 0; j < ROOF.length; j++) {
        if (d <= len[j] || j === ROOF.length - 1) { const [a, b] = ROOF[j], t = d / len[j]; return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]; }
        d -= len[j];
      }
    });
  }
  function glow(x, cx, cy, rx, ry, c) {
    x.save(); x.translate(cx, cy); x.scale(1, ry / rx);
    const g = x.createRadialGradient(0, 0, 0, 0, 0, rx);
    g.addColorStop(0, rgba(c, 0.75)); g.addColorStop(0.35, rgba(c, 0.22)); g.addColorStop(1, rgba(c, 0));
    x.fillStyle = g; x.beginPath(); x.arc(0, 0, rx, 0, 7); x.fill(); x.restore();
  }
  function dot(x, cx, cy, r, c) { x.fillStyle = lit(c) ? pale(c) : "#3b475b"; x.beginPath(); x.arc(cx, cy, r, 0, 7); x.fill(); }

  global.LWHouse = function (canvas) {
    const x = canvas.getContext("2d");
    let last = "";
    return function draw(scene, force) {
      const w = canvas.clientWidth, h = canvas.clientHeight, k = Math.min(2, global.devicePixelRatio || 1);
      if (!w || !h) return;
      const key = [w, h, k, scene.left, scene.right, !!scene.photo, JSON.stringify([scene.roof, scene.ground, scene.spots, scene.windows, scene.marks])].join("|");
      if (!force && key === last) return; // nothing changed since the last frame
      last = key;
      if (canvas.width !== Math.round(w * k)) canvas.width = Math.round(w * k);
      if (canvas.height !== Math.round(h * k)) canvas.height = Math.round(h * k);
      x.setTransform(k, 0, 0, k, 0, 0);
      if (scene.photo) return photo(scene, w, h);
      const inL = scene.left || 0, inR = scene.right || 0, free = w - inL - inR; // parts covered by the sidebar and panel
      const sky = x.createLinearGradient(0, 0, 0, h);
      sky.addColorStop(0, "#070a12"); sky.addColorStop(1, "#101827");
      x.fillStyle = sky; x.fillRect(0, 0, w, h);
      const s = Math.max(h / 300, Math.min(free / 460, h / 262)), left = inL + (free - 600 * s) / 2, top = h - 300 * s;
      x.save(); x.translate(left, top); x.scale(s, s);
      x.fillStyle = "#090d13"; x.fillRect(-4000, 252, 9000, 60);
      for (const [c, d] of PLANES) { x.fillStyle = c; x.fill(new Path2D(d)); }
      const spots = thin(scene.spots || [], 4);
      spots.forEach((c, i) => {
        if (!lit(c)) return;
        const px = SPOTS[Math.floor(i * SPOTS.length / spots.length)], g = x.createLinearGradient(0, 252, 0, 128);
        g.addColorStop(0, rgba(c, 0.62)); g.addColorStop(1, rgba(c, 0));
        x.fillStyle = g; x.beginPath(); x.moveTo(px - 6, 252); x.lineTo(px - 22, 128); x.lineTo(px + 22, 128); x.lineTo(px + 6, 252); x.fill();
      });
      const glass = scene.windows || [];
      WINDOWS.forEach(([a, b, c, d], i) => {
        const col = glass.length ? glass[i % glass.length] : null;
        x.fillStyle = "#0c1119"; x.fillRect(a, b, c, d);
        if (lit(col)) { x.fillStyle = rgba(col, 0.8); x.fillRect(a, b, c, d); }
      });
      x.fillStyle = "#0c1119"; x.fillRect(285, 208, 30, 44);
      x.fillStyle = "#2b3648"; for (const p of [222, 266, 330, 374]) x.fillRect(p, 204, 4, 48);
      const roof = thin(scene.roof || [], 46), at = along(roof.length), ground = thin(scene.ground || [], 12);
      const step = ground.length > 1 ? 360 / (ground.length - 1) : 0;
      x.globalCompositeOperation = "lighter";
      roof.forEach((c, i) => { if (lit(c)) glow(x, at[i][0], at[i][1] + 3, 19, 19, c); });
      ground.forEach((c, i) => { if (lit(c)) glow(x, 120 + i * step, 276 + 6 * Math.sin(i), 34, 13, c); });
      x.globalCompositeOperation = "source-over";
      roof.forEach((c, i) => dot(x, at[i][0], at[i][1], 2.5, c));
      ground.forEach((c, i) => dot(x, 120 + i * step, 276 + 6 * Math.sin(i), 3, c));
      x.restore();
    };
    /* The owner's photo, cropped to fill, with each light where the map says it is. */
    function photo(scene, w, h) {
      const p = scene.photo, s = Math.max(w / 1000, h / 600), ox = (w - 1000 * s) / 2, oy = (h - 600 * s) / 2;
      x.drawImage(p, ox, oy, 1000 * s, 600 * s);
      x.fillStyle = "rgba(5,7,11,.45)"; x.fillRect(0, 0, w, h);
      x.globalCompositeOperation = "lighter";
      for (const m of scene.marks) if (lit(m.c)) glow(x, ox + m.x * 10 * s, oy + m.y * 6 * s, 54, 54, m.c);
      x.globalCompositeOperation = "source-over";
      for (const m of scene.marks) dot(x, ox + m.x * 10 * s, oy + m.y * 6 * s, 5, m.c);
    }
  };
})(window);
