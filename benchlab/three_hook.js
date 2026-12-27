// Put into every 3D page before its own code runs: keeps an eye on what is drawn, and describes it when asked.
(() => {
  let s = 12345;                                   // same "random" numbers for every model
  Math.random = () => { s = (s * 1103515245 + 12345) & 0x7fffffff; return s / 0x7fffffff; };
  const L = window.__lb = { frames: 0, scenes: new Set(), renderer: null, camera: null };
  window.__lbWrap = (Real) => class WebGLRenderer extends Real {
    constructor(p = {}) {
      super({ ...p, preserveDrawingBuffer: true });
      const draw = this.render;
      this.render = (scene, camera) => {
        draw.call(this, scene, camera);
        if (scene && scene.isScene) { L.scenes.add(scene); L.renderer = this; L.camera = camera; L.frames++; }
      };
    }
  };
  window.__lbHook = (T) => { T.WebGLRenderer = window.__lbWrap(T.WebGLRenderer); };
  const shown = () => { const out = []; for (const scene of L.scenes) scene.traverseVisible((o) => { if (o.isMesh && o.geometry) out.push(o); }); return out; };
  const boxOf = (o) => { if (!o.geometry.boundingBox) o.geometry.computeBoundingBox(); o.updateWorldMatrix(true, false); return o.geometry.boundingBox.clone().applyMatrix4(o.matrixWorld); };
  // Where on the screen (0-1) the box is that is nearest to the middle, for a click on it
  window.__lbMiddleBox = () => {
    let best = null;
    for (const o of shown()) if (/Box/.test(o.geometry.type)) {
      const p = boxOf(o).min.clone(); boxOf(o).getCenter(p); p.project(L.camera);
      const d = Math.hypot(p.x, p.y); if (p.z < 1 && d < 1 && (!best || d < best[0])) best = [d, (p.x + 1) / 2, (1 - p.y) / 2];
    }
    return best && best.slice(1);
  };
  // The arrow key that brings the paddle or basket (the lowest wide thing that isn't the floor) under the lowest ball above it
  window.__lbFollow = () => {
    const all = shown().map((o) => ({ round: /Sphere|Icosa/.test(o.geometry.type), b: boxOf(o) }));
    const wide = (b) => b.max.x - b.min.x, middle = (b) => (b.max.x + b.min.x) / 2;
    const balls = all.filter((o) => o.round), biggest = Math.max(...all.map((o) => wide(o.b)));
    const paddle = all.filter((o) => !o.round && wide(o.b) < 0.6 * biggest || !o.round && all.length < 4).sort((p, q) => p.b.min.y - q.b.min.y)[0];
    if (!paddle) return "";
    const ball = balls.filter((o) => o.b.max.y > paddle.b.min.y).sort((p, q) => p.b.min.y - q.b.min.y)[0];
    if (!ball) return "";
    const off = middle(ball.b) - middle(paddle.b);
    return Math.abs(off) < 0.2 * wide(paddle.b) ? "" : off > 0 ? "ArrowRight" : "ArrowLeft";
  };
  // Is it time to jump? Finds the player (what rose straight up after a jump), times a jump, and centres the next one on
  // what is coming. Asked every tenth of a second.
  let player = null, rest = 0, left = 0, last = -9, air = 0.8, old = new Map();
  window.__lbJump = () => {
    const now = performance.now() / 1000, cur = new Map();
    for (const o of shown()) {
      const b = boxOf(o), c = b.getCenter(b.min.clone());
      cur.set(o, { x: c.x, y: c.y, z: c.z, h: b.max.y - b.min.y, r: Math.min(b.max.x - b.min.x, b.max.z - b.min.z) / 2, t: now });
    }
    const was = old; old = cur;
    if (!cur.has(player)) player = null;
    if (!player) for (const [o, c] of cur) {
      const p = was.get(o);
      if (p && c.y - p.y > 0.1 && Math.hypot(c.x - p.x, c.z - p.z) < 0.01) { player = o; rest = p.y; left = p.t; break; }
    }
    if (!player) { if (now - last < 1) return false; last = now; return true; }
    const me = cur.get(player);
    if (me.y > rest + 0.05) { left = left || now; return false; }
    if (left) { air = Math.max(0.2, now - left); left = 0; }
    for (const [o, c] of cur) {
      const p = was.get(o);
      if (!p || o === player || c.h < 0.3 * me.h) continue;
      const vx = (c.x - p.x) / (c.t - p.t), vz = (c.z - p.z) / (c.t - p.t), v = Math.hypot(vx, vz), dx = me.x - c.x, dz = me.z - c.z;
      if (v < 0.5) continue;
      const t = (dx * vx + dz * vz) / (v * v), aside = Math.abs(dx * vz - dz * vx) / v;
      if (t > 0 && t <= air / 2 + 0.05 && aside < c.r + me.r) return true;
    }
    return false;
  };
  window.__lbSnap = () => {
    const out = { t: performance.now(), frames: L.frames, objs: [], lights: [], points: [], shadows: false, fog: false, text: "" };
    out.text = (document.body ? document.body.innerText : "").slice(0, 600);
    if (!L.renderer) return out;
    const cv = L.renderer.domElement;
    out.onpage = document.contains(cv);
    out.shadows = !!L.renderer.shadowMap.enabled;
    const c = L.camera; c.updateMatrixWorld(); out.camera = Array.from(c.matrixWorld.elements);
    const uni = (m) => { try { return m && m.uniforms ? JSON.stringify(Object.values(m.uniforms).map((u) => typeof u.value === "number" ? u.value : 0)) : ""; } catch { return ""; } };
    // how much of an object's box is on the screen (0-1), judged by its outline as the camera sees it
    const seen = (b) => {
      let x0 = 9, y0 = 9, x1 = -9, y1 = -9, front = 0; const v = b.min.clone();
      for (let i = 0; i < 8; i++) {
        v.set(i & 1 ? b.max.x : b.min.x, i & 2 ? b.max.y : b.min.y, i & 4 ? b.max.z : b.min.z).applyMatrix4(c.matrixWorldInverse);
        if (v.z > -1e-3) continue;
        front++; v.applyMatrix4(c.projectionMatrix); x0 = Math.min(x0, v.x); x1 = Math.max(x1, v.x); y0 = Math.min(y0, v.y); y1 = Math.max(y1, v.y);
      }
      if (!front) return 0;
      const part = (lo, hi) => hi - lo < 1e-9 ? 0 : Math.max(0, Math.min(1, hi) - Math.max(-1, lo)) / (hi - lo);
      return (x1 - x0) * (y1 - y0) < 1e-5 ? 0 : part(x0, x1) * part(y0, y1);
    };
    for (const scene of L.scenes) {
      out.fog = out.fog || !!scene.fog;
      scene.updateMatrixWorld(true);
      scene.traverseVisible((o) => {
        if (o.isLight) { out.lights.push(o.type); return; }
        const m = Array.isArray(o.material) ? o.material[0] : o.material;
        const g = o.geometry, pa = g && g.attributes && g.attributes.position;
        if (!pa) return;
        if (o.isPoints) {
          const ys = []; for (let i = 0; i < Math.min(80, pa.count); i++) ys.push(pa.getY(i));
          out.points.push({ count: pa.count, ys, my: o.matrixWorld.elements[13], uni: uni(m) }); return;
        }
        if (!o.isMesh && !o.isLine) return;
        if (!g.boundingBox) g.computeBoundingBox();
        const col = (mm, i) => { let k = mm && mm.color; if (o.instanceColor) { k = k.clone(); o.getColorAt(i, k); }
          if (mm && mm.emissive && mm.emissiveIntensity > 0 && mm.emissive.getHex() && (!k || !k.getHex())) k = mm.emissive; return k ? k.getHex() : null; };
        let sum = 0; for (let i = 0; i < pa.count; i += Math.max(1, Math.floor(pa.count / 40))) sum += pa.getX(i) * 1.3 + pa.getY(i) * 1.7 + pa.getZ(i);
        const put = (mw, i) => {
          if (out.objs.length >= 1500) return;
          const b = g.boundingBox.clone().applyMatrix4(mw), e = mw.elements;
          out.objs.push({ seen: +seen(b).toFixed(3), id: o.uuid + (i == null ? "" : "#" + i), geo: g.type, line: !!o.isLine, verts: pa.count, sum, uni: uni(m), color: col(m, i || 0),
            m: Array.from(e), pos: [e[12], e[13], e[14]], min: b.min.toArray(), max: b.max.toArray(), size: [b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z] });
        };
        if (o.isInstancedMesh) { for (let i = 0; i < o.count; i++) { const mw = o.matrixWorld.clone(); o.getMatrixAt(i, mw); mw.premultiply(o.matrixWorld); put(mw, i); } }
        else put(o.matrixWorld, null);
      });
    }
    const k = document.createElement("canvas"); k.width = 64; k.height = 40;
    const x = k.getContext("2d", { willReadFrequently: true }); x.drawImage(cv, 0, 0, 64, 40);
    out.pix = Array.from(x.getImageData(0, 0, 64, 40).data).filter((_, i) => i % 4 < 3);
    return out;
  };
})();
