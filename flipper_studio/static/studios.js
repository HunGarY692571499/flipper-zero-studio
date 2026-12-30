
/* Grafik & Video, Musik, Agent-Chat */
(() => {
  const S = (s, r = document) => r.querySelector(s);
  const SA = (s, r = document) => Array.from(r.querySelectorAll(s));

  async function japi(path, opts = {}) {
    const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
    const data = await res.json().catch(() => ({ ok: false, error: "Ungültige Antwort" }));
    if (!res.ok || data.ok === false) throw new Error(data.error || data.detail || res.statusText);
    return data;
  }
  const jpost = (path, body = {}) => japi(path, { method: "POST", body: JSON.stringify(body) });
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  function note(el, text, kind = "") { el.textContent = text; el.className = "studio-status" + (kind ? " " + kind : ""); }

  function paint(canvas, px, invert = false) {
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = invert ? "#3a1c00" : "#ff8c00";
    ctx.fillRect(0, 0, 128, 64);
    if (!px) return;
    ctx.fillStyle = invert ? "#ff8c00" : "#3a1c00";
    for (let y = 0; y < px.length; y++) for (let x = 0; x < px[y].length; x++) if (px[y][x]) ctx.fillRect(x, y, 1, 1);
  }

  function downloadBlob(blob, filename) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  }
  async function postDownload(path, body, filename) {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.error || res.statusText);
    }
    downloadBlob(await res.blob(), filename);
  }
  function safeName(s, def) {
    const n = String(s || "").replace(/[^A-Za-z0-9_-]+/g, "_").replace(/^_+|_+$/g, "");
    return (n || def).slice(0, 32);
  }

  // ============================================================ GRAFIK & VIDEO
  const media = { frames: [], idx: 0, playing: true, timer: null, name: "studio_anim", label: "" };

  function mediaShow() {
    const n = media.frames.length;
    const px = n ? media.frames[Math.min(media.idx, n - 1)] : null;
    paint(S("#mediaOled"), px, S("#mediaInvert").checked);
    S("#mediaScrub").max = Math.max(0, n - 1);
    S("#mediaScrub").value = media.idx;
    S("#mediaFrameLabel").textContent = n ? (media.idx + 1) + " / " + n : "0 / 0";
  }
  function mediaTick() {
    clearTimeout(media.timer);
    if (!media.playing || media.frames.length < 2) return;
    const fps = Math.max(1, Math.min(15, Number(S("#mediaFps").value) || 8));
    media.timer = setTimeout(() => {
      if (!S("#view-media").classList.contains("active")) { mediaTick(); return; }
      media.idx = (media.idx + 1) % media.frames.length;
      mediaShow();
      mediaTick();
    }, 1000 / fps);
  }
  function mediaSet(r) {
    media.frames = r.frames || [];
    media.idx = 0;
    media.name = safeName(r.scene && r.scene !== "upload" ? r.scene : (r.filename || "upload").replace(/\.[^.]+$/, ""), "studio_anim");
    media.label = r.scene_label || "";
    if (media.frames.length > 1 && r.fps) S("#mediaFps").value = r.fps;
    media.playing = media.frames.length > 1;
    S("#btnMediaPlay").textContent = media.playing ? "Pause" : "Play";
    mediaShow();
    mediaTick();
    S("#mediaCaption").textContent = "Live-Player · " + media.label + " · " + media.frames.length + " Frame(s) · 128×64 1-Bit";
  }
  window.flipperStudios = window.flipperStudios || {};
  window.flipperStudios.showMedia = (r) => { mediaSet(r); };

  async function mediaGenerate() {
    const btn = S("#btnMediaGenerate");
    btn.disabled = true;
    note(S("#mediaStatus"), "Generiere 128×64-Grafik …");
    try {
      const kind = S("#mediaKind").value;
      const frames = Number(S("#mediaFrames").value) || (kind === "image" ? 1 : 16);
      const r = await jpost("/api/media/generate", {
        prompt: S("#mediaPrompt").value, kind, scene: S("#mediaScene").value,
        frames: kind === "image" ? 1 : frames, use_ai: S("#mediaUseAi").checked,
      });
      mediaSet(r);
      let msg = r.scene_label + " · " + r.frame_count + " Frame(s) · " + r.engine + " · Seed " + r.seed;
      if (r.ai && r.ai.error) msg += " · KI nicht genutzt: " + r.ai.error;
      note(S("#mediaStatus"), msg, "ok");
    } catch (e) { note(S("#mediaStatus"), e.message, "err"); }
    btn.disabled = false;
  }

  let uploadFile = null;
  async function mediaConvert() {
    if (!uploadFile) { note(S("#mediaStatus"), "Bitte zuerst eine Datei wählen.", "err"); return; }
    note(S("#mediaStatus"), "Wandle " + uploadFile.name + " um …");
    try {
      const buf = new Uint8Array(await uploadFile.arrayBuffer());
      let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
      const r = await jpost("/api/media/convert", {
        data_b64: btoa(bin), filename: uploadFile.name, dither: S("#mediaDither").value,
        contrast: Number(S("#mediaContrast").value) || 1, invert: S("#mediaUpInvert").checked,
        fps: Number(S("#mediaUpFps").value) || 8,
      });
      mediaSet(r);
      note(S("#mediaStatus"), uploadFile.name + " umgewandelt · " + r.frame_count + " Frame(s) · " + S("#mediaDither").selectedOptions[0].textContent, "ok");
    } catch (e) { note(S("#mediaStatus"), e.message, "err"); }
  }

  function mediaPayload(extra = {}) {
    return { frames: media.frames, name: media.name, fps: Number(S("#mediaFps").value) || 8, invert: S("#mediaInvert").checked, ...extra };
  }
  function needMedia() {
    if (!media.frames.length) { note(S("#mediaStatus"), "Erst eine Grafik generieren oder hochladen.", "err"); return false; }
    return true;
  }

  function initMedia() {
    japi("/api/media/scenes").then((r) => {
      const sel = S("#mediaScene");
      (r.scenes || []).forEach((s) => { const o = document.createElement("option"); o.value = s.id; o.textContent = s.label; sel.appendChild(o); });
      if (!r.ffmpeg) S("#mediaFormats").textContent = "PNG, JPG, WEBP, GIF (Video benötigt ffmpeg, nicht installiert)";
    }).catch(() => {});
    S("#mediaTabs").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      SA("#mediaTabs button").forEach((x) => x.classList.toggle("active", x === b));
      S("#mediaGenPane").classList.toggle("hidden", b.dataset.mtab !== "gen");
      S("#mediaUploadPane").classList.toggle("hidden", b.dataset.mtab !== "upload");
    });
    S("#mediaChips").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      S("#mediaPrompt").value = b.dataset.prompt;
      mediaGenerate();
    });
    S("#btnMediaGenerate").onclick = mediaGenerate;
    S("#mediaPrompt").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) mediaGenerate(); });
    S("#mediaFile").addEventListener("change", (e) => {
      uploadFile = e.target.files[0] || null;
      if (uploadFile) { S("#mediaDrop strong").textContent = uploadFile.name; mediaConvert(); }
    });
    const drop = S("#mediaDrop");
    drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
    drop.addEventListener("dragleave", () => drop.classList.remove("over"));
    drop.addEventListener("drop", (e) => {
      e.preventDefault(); drop.classList.remove("over");
      uploadFile = e.dataTransfer.files[0] || null;
      if (uploadFile) { S("#mediaDrop strong").textContent = uploadFile.name; mediaConvert(); }
    });
    ["#mediaDither", "#mediaContrast", "#mediaUpInvert", "#mediaUpFps"].forEach((id) => S(id).addEventListener("change", () => { if (uploadFile && !S("#mediaUploadPane").classList.contains("hidden")) mediaConvert(); }));
    S("#btnMediaConvert").onclick = mediaConvert;
    S("#btnMediaPlay").onclick = () => {
      media.playing = !media.playing;
      S("#btnMediaPlay").textContent = media.playing ? "Pause" : "Play";
      mediaTick();
    };
    S("#mediaScrub").addEventListener("input", (e) => {
      media.playing = false;
      S("#btnMediaPlay").textContent = "Play";
      media.idx = Number(e.target.value) || 0;
      mediaShow();
    });
    S("#mediaInvert").addEventListener("change", mediaShow);
    S("#mediaFps").addEventListener("change", mediaTick);
    S("#btnMediaXbm").onclick = async () => {
      if (!needMedia()) return;
      try { await postDownload("/api/media/export", mediaPayload({ format: "xbm" }), media.name + ".h"); note(S("#mediaStatus"), "C-Header " + media.name + ".h exportiert.", "ok"); }
      catch (e) { note(S("#mediaStatus"), e.message, "err"); }
    };
    S("#btnMediaZip").onclick = async () => {
      if (!needMedia()) return;
      try { await postDownload("/api/media/export", mediaPayload({ format: "zip" }), media.name + "_animation.zip"); note(S("#mediaStatus"), "Animationspaket mit frame_N.bm, meta.txt und manifest.txt geladen.", "ok"); }
      catch (e) { note(S("#mediaStatus"), e.message, "err"); }
    };
    S("#btnMediaFlipper").onclick = async () => {
      if (!needMedia()) return;
      try { const r = await jpost("/api/media/upload_flipper", mediaPayload()); note(S("#mediaStatus"), r.message, "ok"); }
      catch (e) { note(S("#mediaStatus"), e.message, "err"); }
    };
    paint(S("#mediaOled"), null);
    jpost("/api/media/generate", { prompt: "Cyberpunk Delfin schwimmt durch Matrix-Regen", kind: "video", frames: 16 })
      .then((r) => { if (!media.frames.length) { mediaSet(r); S("#mediaPrompt").value = r.prompt; note(S("#mediaStatus"), r.scene_label + " · " + r.frame_count + " Frames · " + r.engine, "ok"); } })
      .catch(() => {});
  }

  // ============================================================ MUSIK
  const music = { parsed: null, playing: false, ctx: null, nodes: [], timers: [], startAt: 0, raf: null, history: [] };

  function renderVisBar(activeIdx = -1) {
    const bar = S("#musicVisBar");
    if (!bar) return;
    const evs = (music.parsed && music.parsed.events) ? music.parsed.events.slice(0, 64) : [];
    if (!evs.length) {
      bar.innerHTML = '<span class="muted small">Melodie-Visualizer · Komponiere oder wähle ein Preset</span>';
      return;
    }
    bar.innerHTML = evs.map((e, i) => {
      const h = e.midi ? Math.max(18, Math.min(100, Math.round(((e.midi - 56) / 36) * 100))) : 10;
      const cls = i === activeIdx ? " on" : "";
      return '<i class="' + cls + '" style="height:' + h + '%"></i>';
    }).join("");
  }

  function musicIdle() {
    const c = S("#musicOled");
    const ctx = c.getContext("2d");
    paint(c, null);
    ctx.fillStyle = "#3a1c00";
    drawText(ctx, 4, 3, "SONARIS PIEZO");
    const evs = (music.parsed && music.parsed.events) ? music.parsed.events : [];
    if (evs.length) {
      const top = 13, bottom = 49;
      for (let x = 0; x < 128; x += 4) ctx.fillRect(x, bottom + 1, 2, 1);
      const step = Math.max(1, Math.floor(evs.length / 32));
      const sample = evs.filter((_, i) => i % step === 0).slice(0, 32);
      sample.forEach((e, k) => {
        if (!e.midi) return;
        const norm = Math.max(0, Math.min(1, (e.midi - 60) / 36));
        const h = Math.round(4 + norm * (bottom - top - 4));
        for (let y = bottom - h; y <= bottom; y++) {
          if (y === bottom - h || (y - (bottom - h)) % 2 === 0) ctx.fillRect(k * 4, y, 3, 1);
        }
      });
      drawText(ctx, 4, 54, music.parsed.bpm + " BPM " + music.parsed.note_count + " NOTEN");
    } else {
      for (let x = 0; x < 128; x++) ctx.fillRect(x, 38, 1, 1);
      drawText(ctx, 4, 52, "BEREIT");
    }
    renderVisBar(-1);
  }
  const GLYPH_FALLBACK = null;
  function drawText(ctx, x, y, text) {
    // 3x5 Minimal-Font für HUD-Beschriftung
    const F = {
      A: "010101111101101", B: "110101110101110", C: "011100100100011", D: "110101101101110", E: "111100110100111",
      F: "111100110100100", G: "011100101101011", H: "101101111101101", I: "111010010010111", K: "101101110101101",
      L: "100100100100111", M: "101111111101101", N: "101111111111101", O: "010101101101010", P: "110101110100100",
      R: "110101110101101", S: "011100010001110", T: "111010010010010", U: "101101101101011", V: "101101101101010",
      W: "101101111111101", X: "101101010101101", Y: "101101010010010", Z: "111001010100111", " ": "000000000000000",
      0: "111101101101111", 1: "010110010010111", 2: "110001010100111", 3: "110001010001110", 4: "101101111001001",
      5: "111100110001110", 6: "011100110101010", 7: "111001010010010", 8: "010101010101010", 9: "010101011001110",
      "#": "101111101111101", "-": "000000111000000", ".": "000000000000010",
    };
    ctx.fillStyle = "#3a1c00";
    for (const ch of String(text).toUpperCase()) {
      const g = F[ch] || F[" "];
      for (let i = 0; i < 15; i++) if (g[i] === "1") ctx.fillRect(x + (i % 3), y + Math.floor(i / 3), 1, 1);
      x += 4;
    }
  }

  function renderNotes() {
    const box = S("#musicNotes");
    const ev = (music.parsed && music.parsed.events) || [];
    box.innerHTML = ev.map((e, i) => '<span data-i="' + i + '"' + (e.note === "P" ? ' class="rest"' : "") + ">" + esc(e.note) + "<small>/" + e.duration + (e.dotted ? "." : "") + "</small></span>").join("");
  }

  async function musicParse(showMsg = false) {
    const fmf = S("#musicFmf").value;
    try {
      const r = await jpost("/api/music/parse", { fmf });
      music.parsed = r;
      const v = S("#musicValid");
      if (r.ok) { v.textContent = "Gültig · " + r.note_count + " Noten · " + r.length_s + " s"; v.className = "small ok"; }
      else { v.textContent = "Ungültig: " + r.errors.slice(0, 2).join(" "); v.className = "small err"; }
      renderNotes();
      if (!music.playing) musicIdle();
      if (showMsg) note(S("#musicStatus"), r.ok ? "Das .fmf ist gültig." : "Fehler: " + r.errors.join(" "), r.ok ? "ok" : "err");
      return r;
    } catch (e) { note(S("#musicStatus"), e.message, "err"); return null; }
  }

  function musicLoad(r, label) {
    S("#musicFmf").value = r.fmf;
    music.parsed = r.parsed;
    if (r.name) S("#musicName").value = safeName(r.name, "flipper_track");
    renderNotes();
    musicStop();
    const p = r.parsed || {};
    S("#musicMeta").textContent = (r.bpm || p.bpm) + " BPM · " + p.note_count + " Noten · " + p.length_s + " s";
    let msg = label || ((r.style_label || "") + (r.mood && r.mood !== "neutral" ? " · " + r.mood_label : "") + " · " + (r.engine || ""));
    if (r.form) msg += " · Form " + r.form;
    if (r.ai && r.ai.error) msg += " · " + r.ai.error;
    note(S("#musicStatus"), msg, "ok");
    const v = S("#musicValid");
    v.textContent = p.ok ? "Gültig · " + p.note_count + " Noten · " + p.length_s + " s" : "Ungültig";
    v.className = "small " + (p.ok ? "ok" : "err");
  }
  window.flipperStudios.showMusic = (r) => musicLoad(r);

  async function musicCompose() {
    note(S("#musicStatus"), "Komponiere …");
    try {
      const body = { prompt: S("#musicPrompt").value, style: S("#musicStyle").value, mood: S("#musicMood").value,
        bars: Number(S("#musicBars").value) || 8, use_ai: S("#musicUseAi").checked };
      if (S("#musicBpm").value) body.bpm = Number(S("#musicBpm").value);
      if (S("#musicSeed").value) body.seed = Number(S("#musicSeed").value);
      musicLoad(await jpost("/api/music/compose", body));
    } catch (e) { note(S("#musicStatus"), e.message, "err"); }
  }

  function ensureAudio() {
    if (!music.ctx) music.ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (music.ctx.state === "suspended") music.ctx.resume();
    return music.ctx;
  }

  function piezoVoice(ctx, freq, t0, dur) {
    // Rechteck wie der Flipper-Piezo, leicht bandbegrenzt
    const osc = ctx.createOscillator();
    osc.type = "square";
    osc.frequency.setValueAtTime(freq, t0);
    const hp = ctx.createBiquadFilter(); hp.type = "highpass"; hp.frequency.value = 250;
    const lp = ctx.createBiquadFilter(); lp.type = "lowpass"; lp.frequency.value = 4500; lp.Q.value = 0.8;
    const peak = ctx.createBiquadFilter(); peak.type = "peaking"; peak.frequency.value = 2700; peak.gain.value = 6;
    const g = ctx.createGain();
    const end = t0 + Math.max(0.02, dur - 0.012);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(0.16, t0 + 0.004);
    g.gain.setValueAtTime(0.16, Math.max(t0 + 0.005, end - 0.01));
    g.gain.exponentialRampToValueAtTime(0.0001, end);
    osc.connect(hp); hp.connect(lp); lp.connect(peak); peak.connect(g); g.connect(ctx.destination);
    osc.start(t0);
    osc.stop(end + 0.02);
    music.nodes.push(osc);
  }

  async function musicPlay() {
    const r = await musicParse();
    if (!r || !r.ok) { note(S("#musicStatus"), "Das .fmf ist ungültig und kann nicht abgespielt werden.", "err"); return; }
    musicStop(true);
    const ctx = ensureAudio();
    music.playing = true;
    S("#btnMusicPlay").textContent = "Läuft";
    let t = ctx.currentTime + 0.08;
    music.startAt = t;
    music.timeline = [];
    r.events.forEach((e, i) => {
      const dur = e.ms / 1000;
      if (e.freq > 0) piezoVoice(ctx, e.freq, t, dur * 0.92);
      music.timeline.push({ i, start: t, end: t + dur, e });
      t += dur;
    });
    music.endAt = t;
    musicDraw();
  }

  function musicDraw() {
    if (!music.playing) return;
    const ctx = music.ctx;
    const now = ctx.currentTime;
    const c = S("#musicOled");
    const g = c.getContext("2d");
    paint(c, null);
    const cur = music.timeline.find((x) => now >= x.start && now < x.end);
    SA("#musicNotes span").forEach((s) => s.classList.toggle("on", !!cur && Number(s.dataset.i) === cur.i));
    SA("#musicVisBar i").forEach((el, idx) => el.classList.toggle("on", !!cur && idx === (cur.i % 64)));
    // Klaviatur-Streifen: Tonhöhe C4..C7
    const top = 14, bottom = 50;
    g.fillStyle = "#3a1c00";
    for (let x = 0; x < 128; x += 4) g.fillRect(x, bottom + 1, 2, 1);
    const recent = music.timeline.filter((x) => x.start <= now).slice(-32);
    recent.forEach((x, k) => {
      const bx = k * 4;
      if (!x.e.midi) return;
      const norm = Math.max(0, Math.min(1, (x.e.midi - 60) / 36));
      const h = Math.round(4 + norm * (bottom - top - 4));
      const active = cur && cur.i === x.i;
      for (let y = bottom - h; y <= bottom; y++) {
        if (active || y === bottom - h || (y - (bottom - h)) % 2 === 0) g.fillRect(bx, y, 3, 1);
      }
    });
    // Fortschritt
    const prog = Math.max(0, Math.min(1, (now - music.startAt) / Math.max(0.001, music.endAt - music.startAt)));
    for (let x = 0; x < Math.round(prog * 128); x++) g.fillRect(x, 62, 1, 1);
    const label = cur ? (cur.e.note === "P" ? "PAUSE" : cur.e.note) : (now < music.startAt ? "START" : "ENDE");
    drawText(g, 4, 3, label);
    if (cur && cur.e.freq) drawText(g, 128 - 4 * (String(Math.round(cur.e.freq)).length + 2) - 2, 3, Math.round(cur.e.freq) + "HZ");
    S("#musicNow").textContent = cur ? (cur.e.note === "P" ? "Pause" : cur.e.note + " · " + Math.round(cur.e.freq) + " Hz") : "–";
    if (now > music.endAt + 0.1) { musicStop(); return; }
    music.raf = requestAnimationFrame(musicDraw);
  }

  function musicStop(keepLabel) {
    music.playing = false;
    if (music.raf) cancelAnimationFrame(music.raf);
    music.nodes.forEach((n) => { try { n.stop(); } catch (_) {} });
    music.nodes = [];
    S("#btnMusicPlay").textContent = "Play";
    S("#musicNow").textContent = "–";
    SA("#musicNotes span").forEach((s) => s.classList.remove("on"));
    if (!keepLabel) musicIdle();
  }

  function initMusic() {
    japi("/api/music/options").then((r) => {
      (r.styles || []).forEach((s) => S("#musicStyle").insertAdjacentHTML("beforeend", '<option value="' + s.id + '">' + esc(s.label) + "</option>"));
      (r.moods || []).forEach((s) => S("#musicMood").insertAdjacentHTML("beforeend", '<option value="' + s.id + '">' + esc(s.label) + "</option>"));
      S("#musicPresets").innerHTML = (r.presets || []).map((p) => '<button data-preset="' + p.id + '">' + esc(p.label) + "</button>").join("");
    }).catch(() => {});
    S("#btnMusicCompose").onclick = musicCompose;
    S("#musicPresets").addEventListener("click", async (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      try { const r = await jpost("/api/music/compose", { preset: b.dataset.preset }); musicLoad(r, "Preset: " + r.label); S("#musicName").value = r.id; }
      catch (err) { note(S("#musicStatus"), err.message, "err"); }
    });
    let parseTimer;
    S("#musicFmf").addEventListener("input", () => { clearTimeout(parseTimer); parseTimer = setTimeout(() => musicParse(), 350); });
    S("#btnMusicValidate").onclick = () => musicParse(true);
    S("#btnMusicPlay").onclick = () => { if (music.playing) musicStop(); else musicPlay(); };
    S("#btnMusicStop").onclick = () => musicStop();
    S("#btnMusicDownload").onclick = async () => {
      try { await postDownload("/api/music/download", { fmf: S("#musicFmf").value, name: S("#musicName").value }, safeName(S("#musicName").value, "flipper_track") + ".fmf"); note(S("#musicStatus"), "Datei geladen.", "ok"); }
      catch (e) { note(S("#musicStatus"), e.message, "err"); }
    };
    const save = async (play) => {
      try { const r = await jpost("/api/music/save", { fmf: S("#musicFmf").value, name: S("#musicName").value, play }); note(S("#musicStatus"), r.message, "ok"); }
      catch (e) { note(S("#musicStatus"), e.message, "err"); }
    };
    S("#btnMusicSave").onclick = () => save(false);
    S("#btnMusicDevice").onclick = () => save(true);
    musicIdle();
    jpost("/api/music/compose", { prompt: "Cyberpunk Track", bars: 8 }).then((r) => { if (!S("#musicFmf").value) musicLoad(r); }).catch(() => {});
  }

  // ============================================================ AGENT-CHAT
  let chatPreviewTarget = null;
  let chatPreviewTimer = null;

  async function chatStatus() {
    try {
      const r = await japi("/api/chat/status");
      S("#chatToolCount").textContent = r.tool_count + " aktiv";
      S("#chatDevice").textContent = r.hardware_connected ? "Verbunden" : "VM-Sandbox";
      S("#chatProvider").textContent = r.provider_label || "Keiner (lokaler Router)";
    } catch (_) {}
  }

  function renderChat(messages) {
    const log = S("#chatLog");
    if (!messages || !messages.length) {
      log.innerHTML = '<p class="empty">Schreib dem Flipper-Agenten. Er führt MCP-Tools direkt aus – auch ohne API-Key.</p>';
      return;
    }
    log.innerHTML = messages.map((m) => {
      if (m.role === "user") return '<div class="msg user">' + esc(m.content) + "</div>";
      const cards = (m.calls || []).map((c) => {
        let res = c.text || "";
        try {
          const o = JSON.parse(c.text);
          if (o && typeof o === "object") {
            const slim = { ...o };
            if (Array.isArray(slim.frames)) slim.frames = "[" + slim.frames.length + " Frames 128×64]";
            res = JSON.stringify(slim, null, 2);
          }
        } catch (_) {}
        return '<details class="tool-card' + (c.ok ? "" : " fail") + '"><summary>MCP · ' + esc(c.tool) + (c.ok ? "" : " · Fehler") + " · " + c.ms + " ms</summary>" +
          '<pre class="args">Argumente: ' + esc(JSON.stringify(c.arguments || {})) + "</pre><pre>" + esc(res) + "</pre></details>";
      }).join("");
      const body = window.renderMarkdown ? window.renderMarkdown(m.content || "") : esc(m.content);
      return '<div class="msg assistant">' + body + cards + '<span class="engine">' + esc(m.engine || "") + "</span></div>";
    }).join("");
    log.scrollTop = log.scrollHeight;
  }

  function chatPreview(r) {
    clearInterval(chatPreviewTimer);
    const box = S("#chatPreview");
    if (r.media && r.media.frames && r.media.frames.length) {
      box.classList.remove("hidden");
      chatPreviewTarget = "media";
      S("#chatPreviewLabel").textContent = r.media.scene_label + " · " + r.media.frame_count + " Frames";
      let i = 0;
      const frames = r.media.frames;
      paint(S("#chatOled"), frames[0]);
      if (frames.length > 1) chatPreviewTimer = setInterval(() => { i = (i + 1) % frames.length; paint(S("#chatOled"), frames[i]); }, 125);
      window.flipperStudios.lastMedia = r.media;
    } else if (r.music && r.music.parsed) {
      box.classList.remove("hidden");
      chatPreviewTarget = "music";
      S("#chatPreviewLabel").textContent = (r.music.style_label || r.music.label || "Track") + " · " + r.music.parsed.note_count + " Noten";
      const c = S("#chatOled");
      paint(c, null);
      const g = c.getContext("2d");
      const ev = r.music.parsed.events.filter((e) => e.midi).slice(0, 32);
      ev.forEach((e, k) => {
        const norm = Math.max(0, Math.min(1, (e.midi - 60) / 36));
        const h = Math.round(4 + norm * 40);
        for (let y = 54 - h; y <= 54; y += 2) g.fillRect(k * 4, y, 3, 1);
      });
      g.fillStyle = "#3a1c00";
      drawText(g, 4, 3, "MUSIK");
      window.flipperStudios.lastMusic = r.music;
    }
  }

  async function chatSend(text) {
    text = (text || "").trim();
    if (!text) return;
    const log = S("#chatLog");
    if (log.querySelector(".empty")) log.innerHTML = "";
    log.insertAdjacentHTML("beforeend", '<div class="msg user">' + esc(text) + '</div><div class="typing" id="chatTyping">Agent arbeitet …</div>');
    log.scrollTop = log.scrollHeight;
    S("#btnChatSend").disabled = true;
    try {
      const r = await jpost("/api/chat/send", { message: text });
      renderChat(r.messages);
      chatPreview(r);
    } catch (e) {
      const t = S("#chatTyping"); if (t) t.remove();
      log.insertAdjacentHTML("beforeend", '<div class="msg assistant">' + esc(e.message) + "</div>");
    }
    S("#btnChatSend").disabled = false;
    S("#chatInput").focus();
  }

  function initChat() {
    S("#chatForm").addEventListener("submit", (e) => { e.preventDefault(); const v = S("#chatInput").value; S("#chatInput").value = ""; chatSend(v); });
    S("#chatQuick").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) chatSend(b.dataset.msg); });
    S("#btnChatClear").onclick = async () => { const r = await jpost("/api/chat/clear", {}); renderChat(r.messages); S("#chatPreview").classList.add("hidden"); clearInterval(chatPreviewTimer); };
    S("#btnChatOpenStudio").onclick = () => {
      if (chatPreviewTarget === "media" && window.flipperStudios.lastMedia) window.flipperStudios.showMedia(window.flipperStudios.lastMedia);
      if (chatPreviewTarget === "music" && window.flipperStudios.lastMusic) window.flipperStudios.showMusic(window.flipperStudios.lastMusic);
      const b = S('#views button[data-view="' + chatPreviewTarget + '"]');
      if (b) b.click();
    };
    japi("/api/chat/history").then((r) => renderChat(r.messages)).catch(() => {});
  }

  S("#views").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.view === "chat") chatStatus();
    if (b.dataset.view === "media") { mediaShow(); mediaTick(); }
    if (b.dataset.view !== "music" && music.playing) musicStop();
  });

  initMedia();
  initMusic();
  initChat();

  // ---- Pixel-Editor (128x64) + SD-Bibliotheken ----
  (function initExtras() {
    let pxTool = "pen";
    let drawing = false;
    const canvas = S("#mediaOled");
    if (canvas) {
      canvas.classList.add("editable");
      const ensureFrame = () => {
        if (!media.frames || !media.frames.length) {
          media.frames = [Array.from({ length: 64 }, () => Array(128).fill(0))];
          media.idx = 0;
          media.fps = 1;
        }
      };
      const setPx = (ev) => {
        ensureFrame();
        const rect = canvas.getBoundingClientRect();
        const x = Math.floor(((ev.clientX - rect.left) / rect.width) * 128);
        const y = Math.floor(((ev.clientY - rect.top) / rect.height) * 64);
        if (x < 0 || x >= 128 || y < 0 || y >= 64) return;
        const val = pxTool === "pen" ? 1 : 0;
        const fr = media.frames[media.idx];
        fr[y][x] = val;
        paint(canvas, fr);
      };
      canvas.addEventListener("pointerdown", (ev) => {
        if (media.playing) { media.playing = false; clearInterval(media.timer); S("#btnMediaPlay").textContent = "Play"; }
        drawing = true;
        canvas.setPointerCapture(ev.pointerId);
        setPx(ev);
      });
      canvas.addEventListener("pointermove", (ev) => { if (drawing) setPx(ev); });
      const stopDraw = () => { drawing = false; };
      canvas.addEventListener("pointerup", stopDraw);
      canvas.addEventListener("pointercancel", stopDraw);

      const setTool = (t) => {
        pxTool = t;
        if (S("#btnPxPen")) S("#btnPxPen").classList.toggle("active", t === "pen");
        if (S("#btnPxErase")) S("#btnPxErase").classList.toggle("active", t === "erase");
      };
      if (S("#btnPxPen")) S("#btnPxPen").onclick = () => setTool("pen");
      if (S("#btnPxErase")) S("#btnPxErase").onclick = () => setTool("erase");
      if (S("#btnPxInvert")) S("#btnPxInvert").onclick = () => {
        ensureFrame();
        media.frames[media.idx] = media.frames[media.idx].map((row) => row.map((v) => (v ? 0 : 1)));
        paint(canvas, media.frames[media.idx]);
      };
      if (S("#btnPxClear")) S("#btnPxClear").onclick = () => {
        ensureFrame();
        media.frames[media.idx] = Array.from({ length: 64 }, () => Array(128).fill(0));
        paint(canvas, media.frames[media.idx]);
      };
    }

    async function loadMediaLibrary() {
      const box = S("#mediaLibList");
      if (!box) return;
      try {
        const r = await japi("/api/media/library");
        const items = r.items || [];
        if (!items.length) { box.innerHTML = '<span class="muted small">Noch keine gespeicherten Grafiken auf der SD-Karte.</span>'; return; }
        box.innerHTML = items.map((it) =>
          '<button type="button" class="lib-item" data-mpath="' + esc(it.path) + '"><span>' + esc(it.name) + '</span><small>' + it.frames + 'F · ' + esc(it.target) + '</small></button>'
        ).join("");
      } catch (e) { box.innerHTML = '<span class="muted small">' + esc(e.message) + '</span>'; }
    }
    if (S("#btnMediaLibRefresh")) S("#btnMediaLibRefresh").onclick = loadMediaLibrary;
    if (S("#mediaLibList")) S("#mediaLibList").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-mpath]");
      if (!b) return;
      try {
        const r = await japi("/api/media/load?path=" + encodeURIComponent(b.dataset.mpath));
        mediaSet(r.frames, r.fps, r.name);
        note(S("#mediaStatus"), "Geladen: " + r.name + " (" + r.frame_count + " Frame(s))", "ok");
      } catch (err) { note(S("#mediaStatus"), err.message, "err"); }
    });

    async function loadMusicLibrary() {
      const box = S("#musicLibList");
      if (!box) return;
      try {
        const r = await japi("/api/music/library");
        const items = r.items || [];
        if (!items.length) { box.innerHTML = '<span class="muted small">Noch keine .fmf-Tracks auf der SD-Karte.</span>'; return; }
        box.innerHTML = items.map((it) =>
          '<button type="button" class="lib-item" data-fpath="' + esc(it.path) + '"><span>' + esc(it.name) + '</span><small>' + (it.size || 0) + ' B</small></button>'
        ).join("");
      } catch (e) { box.innerHTML = '<span class="muted small">' + esc(e.message) + '</span>'; }
    }
    if (S("#btnMusicLibRefresh")) S("#btnMusicLibRefresh").onclick = loadMusicLibrary;
    if (S("#musicLibList")) S("#musicLibList").addEventListener("click", async (e) => {
      const b = e.target.closest("[data-fpath]");
      if (!b) return;
      try {
        const r = await japi("/api/music/load?path=" + encodeURIComponent(b.dataset.fpath));
        S("#musicFmf").value = r.fmf;
        music.name = r.name;
        music.parsed = r.parsed;
        musicRenderMeta(r.parsed);
        musicIdle();
        note(S("#musicStatus"), "Geladen: " + r.name + " (" + r.parsed.note_count + " Noten)", "ok");
      } catch (err) { note(S("#musicStatus"), err.message, "err"); }
    });

    loadMediaLibrary();
    loadMusicLibrary();
    if (S("#btnMediaFlipper")) S("#btnMediaFlipper").addEventListener("click", () => setTimeout(loadMediaLibrary, 1200));
    if (S("#btnMusicSave")) S("#btnMusicSave").addEventListener("click", () => setTimeout(loadMusicLibrary, 1200));
    if (S("#btnMusicDevice")) S("#btnMusicDevice").addEventListener("click", () => setTimeout(loadMusicLibrary, 1200));
  })();

})();
