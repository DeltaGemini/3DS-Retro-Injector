/* 3DS Retro Injector: the page's one script. Everything here is an extra: every page works without it.
 * - theme switch (Auto / Light / Dark, remembered in a cookie)
 * - build page: live summaries, the turning 3D banner preview (WebGL; drag to turn it; it stops turning
 *   when the device asks for less motion), GBA screen and icon previews, the sound waveform and player
 * - results page: Copy button for the install address
 */
"use strict";

document.documentElement.classList.add("js");

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/* ---------- theme ---------- */

function setupTheme() {
  const form = $("[data-theme-form]");
  if (!form) return;
  form.addEventListener("change", (e) => {
    const theme = e.target.value;
    if (!["auto", "light", "dark"].includes(theme)) return;
    document.cookie = `theme=${theme}; path=/; max-age=${400 * 24 * 3600}; samesite=lax`;
    document.documentElement.dataset.theme = theme;
    const meta = $('meta[name="color-scheme"]');
    if (meta) meta.content = theme === "auto" ? "light dark" : theme;
  });
}

/* ---------- small matrix helpers (column-major, as WebGL wants) ---------- */

function perspective(fovy, aspect, near, far) {
  const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
  return [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0];
}
function multiply(a, b) {
  const o = new Array(16).fill(0);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) o[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k];
  return o;
}
function rotX(t) { const c = Math.cos(t), s = Math.sin(t); return [1, 0, 0, 0, 0, c, s, 0, 0, -s, c, 0, 0, 0, 0, 1]; }
function rotY(t) { const c = Math.cos(t), s = Math.sin(t); return [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 0, 0, 0, 1]; }
function translate(x, y, z) { return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1]; }

/* ---------- the 3D banner viewer ---------- */

const VERTEX = `
attribute vec3 aPos; attribute vec3 aNormal; attribute vec2 aUv;
uniform mat4 uMvp; uniform mat4 uModel;
varying vec3 vNormal; varying vec2 vUv;
void main() {
  vNormal = (uModel * vec4(aNormal, 0.0)).xyz;
  vUv = aUv;
  gl_Position = uMvp * vec4(aPos, 1.0);
}`;
const FRAGMENT = `
precision mediump float;
varying vec3 vNormal; varying vec2 vUv;
uniform sampler2D uTex; uniform bool uUseTex; uniform vec4 uColour;
void main() {
  vec4 c = uUseTex ? texture2D(uTex, vUv) : uColour;
  if (c.a < 0.5) discard;
  float light = 0.62 + 0.38 * abs(dot(normalize(vNormal), normalize(vec3(0.35, 0.45, 0.82))));
  gl_FragColor = vec4(c.rgb * light, 1.0);
}`;

class Viewer {
  constructor(box) {
    this.box = box;
    this.canvas = document.createElement("canvas");
    this.canvas.setAttribute("role", "img");
    this.canvas.setAttribute("aria-label", "The banner in 3D. Drag to turn it.");
    this.canvas.tabIndex = 0;
    const gl = this.canvas.getContext("webgl", { antialias: true, alpha: true, premultipliedAlpha: false });
    if (!gl) throw new Error("no WebGL");
    this.gl = gl;
    this.program = this.compile();
    this.meshes = [];
    this.yaw = -0.4; this.pitch = 0.12;
    this.spin = 0.25; // radians a second
    this.dragging = false;
    this.reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    this.onMotion = () => this.kick();
    this.reduce.addEventListener("change", this.onMotion);
    this.bindDrag();
    this.last = 0;
    this.frame = this.frame.bind(this);
    this.loadId = 0;
  }
  compile() {
    const gl = this.gl;
    const shader = (type, src) => {
      const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, shader(gl.VERTEX_SHADER, VERTEX));
    gl.attachShader(p, shader(gl.FRAGMENT_SHADER, FRAGMENT));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    this.loc = {
      pos: gl.getAttribLocation(p, "aPos"), normal: gl.getAttribLocation(p, "aNormal"), uv: gl.getAttribLocation(p, "aUv"),
      mvp: gl.getUniformLocation(p, "uMvp"), model: gl.getUniformLocation(p, "uModel"),
      tex: gl.getUniformLocation(p, "uTex"), useTex: gl.getUniformLocation(p, "uUseTex"), colour: gl.getUniformLocation(p, "uColour"),
    };
    return p;
  }
  bindDrag() {
    let x = 0, y = 0;
    this.canvas.addEventListener("pointerdown", (e) => {
      this.dragging = true; x = e.clientX; y = e.clientY;
      this.canvas.setPointerCapture(e.pointerId);
    });
    this.canvas.addEventListener("pointermove", (e) => {
      if (!this.dragging) return;
      this.yaw += (e.clientX - x) * 0.01;
      this.pitch += (e.clientY - y) * 0.01;
      x = e.clientX; y = e.clientY;
      this.kick();
    });
    const end = () => { this.dragging = false; this.kick(); };
    this.canvas.addEventListener("pointerup", end);
    this.canvas.addEventListener("pointercancel", end);
    this.canvas.addEventListener("keydown", (e) => {
      const step = 0.15;
      const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (!moves[e.key]) return;
      e.preventDefault();
      this.yaw += moves[e.key][0]; this.pitch += moves[e.key][1];
      this.kick();
    });
  }
  turning() { return !this.dragging && !this.reduce.matches && this.meshes.length > 0; }
  kick() { if (!this.raf) this.raf = requestAnimationFrame(this.frame); }
  frame(t) {
    this.raf = 0;
    const dt = this.last ? Math.min((t - this.last) / 1000, 0.1) : 0;
    this.last = t;
    if (this.turning()) this.yaw += this.spin * dt;
    this.draw();
    if (this.turning()) this.kick(); else this.last = 0;
  }
  async load(url) {
    const id = ++this.loadId;
    const res = await fetch(url, { credentials: "same-origin" });
    if (!res.ok) throw new Error(`preview ${res.status}`);
    const scene = await res.json();
    const gl = this.gl;
    const meshes = [];
    await Promise.all(scene.meshes.map(async (m) => {
      const mesh = { count: m.indices.length, colour: m.colour.map((c) => c / 255), tex: null };
      const buf = (target, data) => { const b = gl.createBuffer(); gl.bindBuffer(target, b); gl.bufferData(target, data, gl.STATIC_DRAW); return b; };
      mesh.pos = buf(gl.ARRAY_BUFFER, new Float32Array(m.positions));
      mesh.normal = buf(gl.ARRAY_BUFFER, new Float32Array(m.normals));
      mesh.uv = buf(gl.ARRAY_BUFFER, new Float32Array(m.uvs));
      mesh.index = buf(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(m.indices));
      if (m.textureUrl) mesh.tex = await this.texture(m.textureUrl, m.wrap);
      meshes.push(mesh);
    }));
    if (id !== this.loadId) return; // a newer choice arrived meanwhile
    this.dispose();
    this.meshes = meshes;
    const [lo, hi] = scene.bounds;
    this.centre = lo.map((v, i) => (v + hi[i]) / 2);
    this.radius = Math.max(Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) / 2, 0.001);
    if (!this.canvas.isConnected) this.box.prepend(this.canvas);
    this.resize();
    this.kick();
  }
  texture(url, wrap) {
    const gl = this.gl;
    return new Promise((resolve) => {
      const img = new Image();
      img.onload = () => {
        const t = gl.createTexture();
        gl.bindTexture(gl.TEXTURE_2D, t);
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
        const mode = (w) => (w === 2 ? gl.REPEAT : w === 3 ? gl.MIRRORED_REPEAT : gl.CLAMP_TO_EDGE);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, mode(wrap[0]));
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, mode(wrap[1]));
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
        resolve(t);
      };
      img.onerror = () => resolve(null);
      img.src = url;
    });
  }
  dispose() {
    const gl = this.gl;
    for (const m of this.meshes) {
      [m.pos, m.normal, m.uv, m.index].forEach((b) => gl.deleteBuffer(b));
      if (m.tex) gl.deleteTexture(m.tex);
    }
    this.meshes = [];
  }
  clear() { this.dispose(); this.canvas.remove(); }
  resize() {
    const r = this.box.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.width = Math.max(1, Math.round(r.width * dpr));
    this.canvas.height = Math.max(1, Math.round(r.height * dpr));
    this.kick();
  }
  draw() {
    const gl = this.gl;
    if (!this.meshes.length) return;
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);
    gl.clearColor(0, 0, 0, 0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.useProgram(this.program);
    const fov = 0.6, aspect = this.canvas.width / this.canvas.height;
    const fit = this.radius / Math.sin(fov / 2) / Math.min(1, aspect) * 0.82;
    const model = multiply(rotX(this.pitch), multiply(rotY(this.yaw), translate(-this.centre[0], -this.centre[1], -this.centre[2])));
    const view = translate(0, 0, -fit);
    const mvp = multiply(perspective(fov, aspect, fit / 20, fit * 4), multiply(view, model));
    gl.uniformMatrix4fv(this.loc.mvp, false, new Float32Array(mvp));
    gl.uniformMatrix4fv(this.loc.model, false, new Float32Array(model));
    for (const m of this.meshes) {
      const attr = (loc, b, n) => { if (loc < 0) return; gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, n, gl.FLOAT, false, 0, 0); };
      attr(this.loc.pos, m.pos, 3); attr(this.loc.normal, m.normal, 3); attr(this.loc.uv, m.uv, 2);
      gl.uniform1i(this.loc.useTex, m.tex ? 1 : 0);
      gl.uniform4fv(this.loc.colour, m.colour);
      if (m.tex) { gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, m.tex); gl.uniform1i(this.loc.tex, 0); }
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, m.index);
      gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_SHORT, 0);
    }
  }
}

/* ---------- build page ---------- */

function checkedValue(form, name) {
  const el = form.querySelector(`input[name="${name}"]:checked`);
  return el ? el : null;
}

function setupBuild() {
  const form = $("[data-build]");
  if (!form) return;
  const defaults = JSON.parse(form.dataset.defaults || "{}");
  const exts = JSON.parse(form.dataset.exts || "{}");
  let system = "gba";

  // phone: sections start folded (the summary line says what each is set to); desktop: they stay open
  const phone = window.matchMedia("(max-width: 720px)");
  const sections = $$("[data-sec]", form);
  if (phone.matches) sections.slice(1).forEach((s) => { s.open = false; });
  sections.slice(0, -1).forEach((s) => s.querySelector("summary").addEventListener("click", (e) => {
    if (window.matchMedia("(min-width: 900px)").matches && s.open) e.preventDefault();
  }));

  const sum = (key, text) => { const el = $(`[data-sum="${key}"]`, form); if (el) el.textContent = text; };
  const label = (name) => { const el = checkedValue(form, name); return el ? el.dataset.label || el.value : ""; };

  // ROM
  const rom = $("[data-rom]", form), title = $("[data-title]", form), titleOut = $("[data-title-out]");
  rom.addEventListener("change", () => {
    const f = rom.files[0];
    if (!f) return;
    const ext = (f.name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
    const found = exts[ext];
    system = found ? found[0] : "gba";
    $("[data-rom-name]", form).textContent = f.name;
    $("[data-rom-info]", form).textContent = `${found ? found[1] : "Unknown console"} · ${(f.size / 1048576).toFixed(1)} MiB`;
    title.placeholder = f.name.replace(/\.[^.]+$/, "").slice(0, 40);
    updateDefault();
    updateTitle();
    updateLook();
  });
  const updateTitle = () => {
    const t = title.value.trim() || title.placeholder !== "From the file name" && title.placeholder || "Game title";
    titleOut.textContent = t;
    sum("rom", t);
  };
  title.addEventListener("input", updateTitle);

  // Engine summary
  form.addEventListener("change", (e) => { if (e.target.name === "engine") sum("engine", label("engine")); });

  // Banner model, colours and the viewer
  const defaultName = $("[data-default-name]", form), defaultThumb = $("[data-default-thumb]", form);
  const consoleName = () => { const hit = Object.values(exts).find((v) => v[0] === system); return hit ? hit[1] : system; };
  function updateDefault() {
    const d = defaults[system];
    defaultName.textContent = `${consoleName()}: ${d ? d.name : "plain banner"}`;
    defaultThumb.replaceChildren();
    if (d) {
      const img = document.createElement("img");
      img.src = `/preview/model/${encodeURIComponent(d.id)}.png?system=${system}`;
      img.alt = ""; img.width = 160; img.height = 100;
      defaultThumb.append(img);
    } else {
      const span = document.createElement("span"); span.className = "thumb-none"; span.textContent = "Plain banner";
      defaultThumb.append(span);
    }
  }
  const colourOf = (pick) => {
    const el = checkedValue(form, pick);
    if (!el || el.value === "keep") return "";
    if (el.value === "custom") return el.closest("label").querySelector("[data-custom-colour]").value;
    return el.dataset.hex || "";
  };
  const modelId = () => { const el = checkedValue(form, "banner_model"); return el && el.value ? el.value : (defaults[system] || {}).id || ""; };

  const box = $("[data-viewer]"), still = $("[data-still]", box), empty = $("[data-viewer-empty]", box);
  const tag = $("[data-viewer-tag]"), hint = $("[data-viewer-hint]");
  let viewer = null;
  try { viewer = box ? new Viewer(box) : null; } catch (err) { viewer = null; }
  if (viewer) {
    new ResizeObserver(() => viewer.resize()).observe(box);
  }
  let timer = 0;
  function updateLook() {
    const frame = colourOf("frame_pick"), cart = colourOf("cart_pick");
    for (const pick of ["frame_pick", "cart_pick"]) {
      const out = $(`[data-swatch-name="${pick}"]`, form), el = checkedValue(form, pick);
      if (out && el) out.textContent = el.value === "custom" ? `Custom ${colourOf(pick)}` : el.dataset.label;
    }
    const id = modelId();
    const chosen = checkedValue(form, "banner_model");
    const modelName = chosen && chosen.value ? chosen.dataset.label : (defaults[system] ? defaults[system].name : "Plain banner");
    sum("look", [modelName, frame && $(`[data-swatch-name="frame_pick"]`, form).textContent, cart && $(`[data-swatch-name="cart_pick"]`, form).textContent].filter(Boolean).join(" · "));
    clearTimeout(timer);
    timer = setTimeout(() => showModel(id, frame, cart), 200);
  }
  async function showModel(id, frame, cart) {
    if (!id) {
      if (viewer) viewer.clear();
      if (still) still.hidden = true;
      empty.hidden = false; tag.hidden = true; hint.textContent = "";
      return;
    }
    empty.hidden = true;
    const q = new URLSearchParams({ system });
    if (frame) q.set("frame", frame);
    if (cart) q.set("cart", cart);
    const base = `/preview/model/${encodeURIComponent(id)}`;
    if (viewer) {
      try {
        await viewer.load(`${base}.json?${q}`);
        if (still) still.hidden = true;
        tag.hidden = false;
        hint.textContent = viewer.reduce.matches ? "Drag to turn it" : "Turns slowly · drag to turn it";
        return;
      } catch (err) { viewer.clear(); }
    }
    let img = still || $("img", box);
    if (!img) { img = document.createElement("img"); img.className = "still"; img.alt = "The banner with the chosen model and colours"; box.prepend(img); }
    img.src = `${base}.png?${q}`;
    img.hidden = false;
    tag.hidden = true;
    hint.textContent = "";
  }
  form.addEventListener("change", (e) => {
    if (["banner_model", "frame_pick", "cart_pick"].includes(e.target.name)) updateLook();
  });
  $$("[data-custom-colour]", form).forEach((c) => c.addEventListener("input", () => {
    const radio = c.closest("label").querySelector('input[type="radio"]');
    radio.checked = true;
    updateLook();
  }));
  if (viewer) updateLook();

  // GBA screen
  const gbaImg = $("[data-gba-img]"), gbaOut = $("[data-gba-out]"), bright = $("[data-bright]", form), brightOut = $("[data-bright-out]", form);
  let gbaTimer = 0;
  function updateGba() {
    const colour = checkedValue(form, "gba_colour").value;
    brightOut.textContent = bright.value;
    gbaOut.textContent = `${label("gba_colour")} · ${bright.value}%`;
    sum("gba", `${label("gba_colour")} · ${bright.value}% · lid ${label("lid").replace("…", "")}`);
    clearTimeout(gbaTimer);
    gbaTimer = setTimeout(() => { gbaImg.src = `/preview/gba-screen.png?colour=${colour}&brightness=${bright.value}`; }, 120);
  }
  bright.addEventListener("input", updateGba);
  form.addEventListener("change", (e) => { if (["gba_colour", "lid"].includes(e.target.name)) updateGba(); });

  // Icon picture
  const icon = $("[data-icon]", form), iconImg = $("[data-icon-img]"), iconNone = $("[data-icon-none]");
  icon.addEventListener("change", () => {
    const f = icon.files[0];
    if (!f) { iconImg.hidden = true; iconNone.hidden = false; return; }
    const reader = new FileReader();
    reader.onload = () => { iconImg.src = reader.result; iconImg.hidden = false; iconNone.hidden = true; };
    reader.readAsDataURL(f);
  });

  setupSound(form);
}

/* ---------- banner sound: waveform, 3-second window, play ---------- */

function setupSound(form) {
  const input = $("[data-sound]", form), wave = $("[data-wave]", form), canvas = $("[data-wave-canvas]", form);
  const start = $("[data-sound-start]", form), play = $("[data-play]", form), info = $("[data-wave-info]", form);
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!input || !AC) return;
  let ctx = null, buffer = null, peaks = null, source = null;
  const LENGTH = 3;
  const startAt = () => Math.min(Math.max(parseFloat(start.value) || 0, 0), buffer ? Math.max(buffer.duration - LENGTH, 0) : 0);

  function draw() {
    if (!peaks) return;
    const g = canvas.getContext("2d"), w = canvas.width, h = canvas.height;
    const style = getComputedStyle(document.documentElement);
    g.clearRect(0, 0, w, h);
    const s = startAt() / buffer.duration * w, e = Math.min((startAt() + LENGTH) / buffer.duration * w, w);
    g.fillStyle = style.getPropertyValue("--accent-soft");
    g.fillRect(s, 0, Math.max(e - s, 2), h);
    for (let x = 0; x < w; x++) {
      const v = peaks[x] * (h / 2 - 2);
      g.fillStyle = x >= s && x <= e ? style.getPropertyValue("--accent") : style.getPropertyValue("--muted");
      g.fillRect(x, h / 2 - v, 1, Math.max(1, v * 2));
    }
    g.strokeStyle = style.getPropertyValue("--accent");
    g.lineWidth = 2;
    g.strokeRect(s + 1, 1, Math.max(e - s - 2, 2), h - 2);
  }
  input.addEventListener("change", async () => {
    stop();
    buffer = null; peaks = null; wave.hidden = true; play.hidden = true;
    const f = input.files[0];
    if (!f) return;
    try {
      ctx = ctx || new AC();
      buffer = await ctx.decodeAudioData(await f.arrayBuffer());
    } catch (err) {
      return; // this browser can't read the file: the server still converts it; type the start time
    }
    const data = buffer.getChannelData(0), w = canvas.width, step = Math.max(1, Math.floor(data.length / w));
    peaks = new Float32Array(w);
    for (let x = 0; x < w; x++) {
      let m = 0;
      for (let i = x * step; i < Math.min((x + 1) * step, data.length); i += 16) m = Math.max(m, Math.abs(data[i]));
      peaks[x] = m;
    }
    const mins = Math.floor(buffer.duration / 60), secs = (buffer.duration % 60).toFixed(1).padStart(4, "0");
    info.textContent = `${f.name} · ${mins}:${secs} · drag the window to choose the 3 seconds`;
    wave.hidden = false; play.hidden = false;
    draw();
  });
  start.addEventListener("input", draw);
  let dragging = false;
  const seek = (e) => {
    const r = canvas.getBoundingClientRect();
    const t = (e.clientX - r.left) / r.width * buffer.duration - LENGTH / 2;
    start.value = Math.max(0, Math.min(t, buffer.duration - LENGTH)).toFixed(1);
    draw();
  };
  canvas.addEventListener("pointerdown", (e) => { if (!buffer) return; dragging = true; canvas.setPointerCapture(e.pointerId); seek(e); });
  canvas.addEventListener("pointermove", (e) => { if (dragging) seek(e); });
  canvas.addEventListener("pointerup", () => { dragging = false; });
  function stop() { if (source) { try { source.stop(); } catch (err) { /* already stopped */ } source = null; } }
  play.addEventListener("click", () => {
    if (!buffer) return;
    stop();
    const gain = ctx.createGain(), now = ctx.currentTime;
    gain.gain.setValueAtTime(1, now);
    gain.gain.setValueAtTime(1, now + LENGTH - 0.4);
    gain.gain.linearRampToValueAtTime(0, now + LENGTH);
    source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(gain).connect(ctx.destination);
    source.start(now, startAt(), LENGTH);
  });
  const scheme = window.matchMedia("(prefers-color-scheme: dark)");
  scheme.addEventListener("change", draw);
  new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
}

/* ---------- results page ---------- */

function setupCopy() {
  const button = $("[data-copy]"), text = $("[data-copy-text]");
  if (!button || !text || !navigator.clipboard) return;
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(text.textContent.trim());
      button.textContent = "Copied";
      setTimeout(() => { button.textContent = "Copy"; }, 1500);
    } catch (err) { /* the address stays selectable */ }
  });
}

/* ---------- file drop areas: show what was chosen ---------- */

function setupDrops() {
  $$(".drop input.file:not([data-rom])").forEach((input) => {
    const strong = input.closest(".drop").querySelector(".drop-text strong");
    const empty = strong.textContent;
    input.addEventListener("change", () => {
      const names = Array.from(input.files).map((f) => f.name);
      strong.textContent = names.length ? names.join(", ") : empty;
    });
  });
}

setupTheme();
setupDrops();
setupBuild();
setupCopy();
