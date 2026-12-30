const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await res.json().catch(() => ({ ok: false, error: "Ungültige Antwort" }));
  if (!res.ok) throw new Error(data.error || data.detail || res.statusText);
  return data;
}
const post = (path, body = {}) => api(path, { method: "POST", body: JSON.stringify(body) });

let toastTimer;
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (err ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = "toast"; }, 3200);
}
function escapeHtml(s) {
  return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

let studioApp = "";
let files = {};
let currentFile = "main.c";
let hardwareConnected = false;
let cfg = null;
let cfgKey = "grok_build";

function drawOled(canvas, pixels) {
  if (!canvas || !pixels) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width, h = canvas.height;
  ctx.fillStyle = "#ff8c00";
  ctx.fillRect(0, 0, w, h);
  ctx.fillStyle = "#3a1c00";
  for (let y = 0; y < pixels.length; y++) {
    const row = pixels[y] || [];
    for (let x = 0; x < row.length; x++) {
      if (row[x]) ctx.fillRect(x, y, 1, 1);
    }
  }
}

async function refreshScreen() {
  const scr = await api("/api/screen");
  drawOled($("#studioOled"), scr.pixels);
  return scr;
}

function setView(name) {
  $$("#views button").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
  if (name === "device") { refreshStatus().then(() => runDiagnose()).catch(() => {}); loadIr(); loadSd("/ext"); }
  if (name === "providers") loadProviders().catch((e) => toast(e.message, true));
  if (name === "code") { loadProjects(); loadMcp(); if (studioApp) openProject(studioApp); }
}

$("#views").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) setView(b.dataset.view);
});

let lastHw = false;
let selectedPort = null;
let lastFix = "";

function deviceName(st) {
  const d = st.device || {};
  const ports = (st.ports && st.ports.usb) || [];
  const active = ports.find((p) => d.port && p.port === d.port) || ports.find((p) => p.is_flipper);
  return d.hardware_name || (active && active.flipper_name) || d.name || d.model || "Flipper";
}

function portBadge(p) {
  const s = p.status || "Bereit";
  let cls = "ok";
  if (s.startsWith("Gesperrt") || s === "fehlt") cls = "warn";
  else if (s === "Belegt") cls = "busy";
  return `<span class="badge ${cls}">${escapeHtml(s)}</span>`;
}

function renderPorts(st) {
  const usb = (st.ports && st.ports.usb) || [];
  const bt = ((st.ports && st.ports.bluetooth) || []).filter((p) => p.exists !== false);
  const all = usb.concat(bt);
  if (selectedPort && !all.some((p) => p.port === selectedPort)) selectedPort = null;
  if (!selectedPort) {
    const f = usb.find((p) => p.is_flipper) || usb[0];
    if (f) selectedPort = f.port;
  }
  const html = all.map((p) => {
    const kind = p.kind === "bluetooth" ? "Bluetooth" : (p.is_flipper ? "Flipper Zero" : "USB-Seriell");
    const nm = p.flipper_name ? " · " + p.flipper_name : "";
    const busy = (p.busy_by && p.busy_by.length) ? `<small class="muted">belegt von ${escapeHtml(p.busy_by.join(", "))}</small>` : "";
    return `<button type="button" class="port-item ${p.port === selectedPort ? "selected" : ""}" data-port="${escapeHtml(p.port)}">
      <span class="port-main"><b>${escapeHtml(p.port)}</b><small>${escapeHtml(kind + nm)}</small>${busy}</span>${portBadge(p)}</button>`;
  }).join("") || `<div class="port-empty muted">Kein Flipper an USB gefunden. Flipper per Datenkabel anstecken und „Neu suchen“ drücken.</div>`;
  $("#portList").innerHTML = html;
  $("#devicePortList").innerHTML = html;
  const locked = all.find((p) => p.port === selectedPort && p.status && p.status.startsWith("Gesperrt"));
  if (locked) showFix(locked.fix_command, `Kein Zugriff auf ${locked.port}. Der Port gehört der Gruppe ${locked.group}.`);
  else if (!lastFix) showFix(null);
}

function showFix(cmd, text) {
  lastFix = cmd || "";
  ["#permFix", "#modalPerm"].forEach((sel) => $(sel).classList.toggle("hidden", !cmd));
  if (cmd) {
    $("#permCmd").textContent = cmd;
    $("#modalPermCmd").textContent = cmd;
    if (text) $("#permText").textContent = text;
  }
}

function renderChecklist(steps) {
  if (!steps) return;
  ["#diagChecklist", "#modalChecklist"].forEach((sel) => {
    $$(sel + " li").forEach((li) => {
      const st = steps.find((s) => s.key === li.dataset.step);
      if (!st) return;
      li.className = st.state || (st.ok ? "ok" : st.ok === false ? "fail" : "pending");
      li.querySelector("small").textContent = st.detail || "";
    });
  });
}

function showConnectError(msg) {
  ["#connectError", "#modalError"].forEach((sel) => {
    $(sel).classList.toggle("hidden", !msg);
    $(sel).textContent = msg || "";
  });
}

function updateIrGuard() {
  $("#irGuard").classList.toggle("hidden", hardwareConnected);
}

async function refreshStatus() {
  const st = await api("/api/status");
  hardwareConnected = !!st.hardware_connected;
  const name = deviceName(st);
  const d = st.device || {};
  $("#connDot").classList.toggle("on", hardwareConnected);
  $("#connLabel").textContent = hardwareConnected ? "VERBUNDEN: " + String(name).toUpperCase() : "GERÄT VERBINDEN";
  $("#btnConnect").classList.toggle("linked", hardwareConnected);
  $("#statusLed").classList.toggle("on", hardwareConnected);
  const lost = !hardwareConnected && !!st.connection_lost;
  const summary = hardwareConnected ? `Verbunden: ${name}${d.port ? " (" + d.port + ")" : ""}` : (lost ? "Verbindung verloren" : "Nicht verbunden");
  $("#deviceSummary").textContent = summary;
  $("#connectState").textContent = summary;
  const fw = [d.firmware, d.version].filter(Boolean).join(" ");
  const sub = hardwareConnected ? (fw ? "Firmware: " + fw : "Flipper antwortet über die CLI.")
    : (lost ? `Flipper ${st.last_port || ""} wurde getrennt. ` + (st.auto_reconnect ? "Auto-Reconnect ist aktiv." : "") : "Noch kein Flipper verbunden.");
  if (hardwareConnected !== lastHw) {
    lastHw = hardwareConnected;
    if (hardwareConnected) loadTelemetry();
    else { renderTelemetry(null); if (displayMode === "device") setDisplayMode("preview"); }
    if ($("#view-device").classList.contains("active")) loadSd($("#sdPath").value || "/ext");
  }
  $("#deviceSub").textContent = sub;
  $("#modalSub").textContent = sub;
  $("#statusCardDot").classList.toggle("on", hardwareConnected);
  $("#modalDot").classList.toggle("on", hardwareConnected);
  $("#statusCard").classList.toggle("connected", hardwareConnected);
  renderPorts(st);
  updateIrGuard();
  return st;
}

async function runDiagnose(port) {
  try {
    const q = port || selectedPort;
    const d = await api("/api/diagnose" + (q ? "?port=" + encodeURIComponent(q) : ""));
    renderChecklist(d.steps);
    if (d.error_code === "PERMISSION_DENIED" && d.fix_command) showFix(d.fix_command, d.error);
    else if (d.ok) showFix(null);
    showConnectError(d.ok || d.error_code === "NO_DEVICE" ? "" : (d.error || ""));
    return d;
  } catch (e) {
    toast(e.message, true);
  }
}

async function connectMode(mode, port) {
  showConnectError("");
  try {
    const body = { mode };
    if (port) body.port = port;
    else if (mode === "usb" && selectedPort && !selectedPort.includes("rfcomm")) body.port = selectedPort;
    const st = await post("/api/connect", body);
    if (st.hardware_connected) {
      toast("Verbunden: " + deviceName(st));
      showFix(null);
      await runDiagnose(st.device && st.device.port);
    } else if (st.ok === false) {
      renderChecklist((st.diagnostics || {}).steps);
      showConnectError((st.error || "Verbindung fehlgeschlagen") + (st.error_code ? " [" + st.error_code + "]" : ""));
      if (st.error_code === "PERMISSION_DENIED" && st.fix_command) showFix(st.fix_command, st.error);
      toast(st.error || "Kein Gerät verbunden", true);
    }
    await refreshStatus();
    return st;
  } catch (e) {
    showConnectError(e.message);
    toast(e.message, true);
    await refreshStatus().catch(() => {});
  }
}

async function disconnectDevice() {
  try {
    await post("/api/disconnect", {});
    toast("Gerät getrennt");
    showConnectError("");
  } catch (e) { toast(e.message, true); }
  await refreshStatus().catch(() => {});
}

function onPortClick(e) {
  const b = e.target.closest("[data-port]");
  if (!b) return;
  selectedPort = b.dataset.port;
  $$(".port-item").forEach((x) => x.classList.toggle("selected", x.dataset.port === selectedPort));
}
$("#portList").addEventListener("click", onPortClick);
$("#devicePortList").addEventListener("click", onPortClick);

$("#btnConnect").onclick = async () => {
  $("#connectModal").classList.remove("hidden");
  await refreshStatus();
  await runDiagnose();
};
$("#btnConnectClose").onclick = () => $("#connectModal").classList.add("hidden");
$("#btnModalScan").onclick = async () => { await refreshStatus(); await runDiagnose(); };
$("#btnScanUsb").onclick = async () => { await refreshStatus(); await runDiagnose(); };
$("#btnDiagnose").onclick = $("#btnModalDiagnose").onclick = () => runDiagnose();
$("#btnConnectUsb").onclick = $("#btnModalUsb").onclick = () => connectMode("usb");
$("#btnConnectBt").onclick = () => connectMode("bluetooth", $("#btPort").value.trim() || undefined);
$("#btnModalBt").onclick = () => connectMode("bluetooth", $("#btPortModal").value.trim() || undefined);
$("#btnDisconnect").onclick = $("#btnModalDisconnect").onclick = () => disconnectDevice();
$("#btnIrConnect").onclick = async () => {
  await connectMode("usb");
  if (!hardwareConnected) $("#connectModal").classList.remove("hidden");
};

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast("Kopiert"); }
  catch (e) { toast(text); }
}
$("#btnCopyPerm").onclick = () => copyText($("#permCmd").textContent);
$("#btnCopyModalPerm").onclick = () => copyText($("#modalPermCmd").textContent);

function pressVisual(key) {
  const btn = document.querySelector(`.flipper [data-key="${key}"]`);
  if (!btn) return;
  btn.classList.add("pressed");
  setTimeout(() => btn.classList.remove("pressed"), 140);
}

let displayMode = "preview";
let mirrorTimer = null;

async function mirrorDevice() {
  if (!hardwareConnected) return;
  try {
    const r = await api("/api/device/screenshot");
    if (r.ok && r.pixels) drawOled($("#studioOled"), r.pixels);
    else if (r.error) $("#previewCaption").textContent = "Live vom Gerät · " + r.error;
  } catch (e) { /* nächster Versuch */ }
}

function setDisplayMode(mode) {
  displayMode = mode === "device" && hardwareConnected ? "device" : "preview";
  $$("#displayMode button").forEach((b) => b.classList.toggle("active", b.dataset.display === displayMode));
  clearInterval(mirrorTimer);
  mirrorTimer = null;
  if (displayMode === "device") {
    $("#previewCaption").textContent = "Live-Display · echter Flipper-Bildschirm";
    mirrorDevice();
    mirrorTimer = setInterval(mirrorDevice, 1500);
  } else {
    $("#previewCaption").textContent = "Live-Display · " + (studioApp || "App-Vorschau") + " · Tasten: Pfeile, Enter = OK, Esc/Backspace = Zurück";
    refreshScreen().catch(() => {});
  }
}

async function pressKey(key, hardware) {
  pressVisual(key);
  try {
    if (hardwareConnected) {
      await post("/api/hardware/input", { key });
      if (displayMode === "device") setTimeout(mirrorDevice, 250);
      return;
    }
    const scr = await post("/api/input", { key });
    drawOled($("#studioOled"), scr.pixels);
  } catch (e) { toast(e.message, true); }
}

$("#flipper").addEventListener("click", (e) => {
  const b = e.target.closest("[data-key]");
  if (b) pressKey(b.dataset.key, true);
});

document.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (["input", "textarea", "select"].includes(tag)) return;
  const map = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "ok", Escape: "back", Backspace: "back" };
  if (map[e.key]) { e.preventDefault(); pressKey(map[e.key], false); }
});

function addTurn(html, cls) {
  const box = $("#agentTimeline");
  const empty = box.querySelector(".empty");
  if (empty) empty.remove();
  const div = document.createElement("div");
  div.className = "card " + (cls || "");
  div.innerHTML = html;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

function stepLabel(ev) {
  if (ev.type === "plan") return "Plan";
  if (ev.type === "fix") return "Korrektur";
  if (ev.type === "check") return ev.ok ? "Check bestanden" : "Check";
  if (ev.type === "snapshot") return "Version " + ev.version;
  if (ev.type === "tool") return "Dateien · " + (ev.text || ev.path || "");
  return ev.text || ev.type;
}

async function loadProjects() {
  const data = await api("/api/vibecode/projects");
  const sel = $("#projectSwitch");
  const current = studioApp;
  sel.innerHTML = '<option value="">Neues Projekt</option>' + (data.projects || []).map((p) => `<option value="${escapeHtml(p)}">${escapeHtml(p)}</option>`).join("");
  if (current) sel.value = current;
}

async function openProject(appid) {
  if (!appid) return;
  studioApp = appid;
  const proj = await api("/api/vibecode/project?appid=" + encodeURIComponent(appid));
  files = proj.files || {};
  currentFile = files["main.c"] ? "main.c" : Object.keys(files)[0];
  renderTree();
  if (currentFile) showFile(currentFile);
  if (files["main.c"]) {
    const r = await post("/api/fap/run", { appid, source: files["main.c"] });
    if (r.screen) drawOled($("#studioOled"), r.screen.pixels);
  }
  const companion = files["companion/index.html"] || files["companion/dashboard.html"];
  $("#btnCompanion").classList.toggle("hidden", !companion);
  const fz = (u) => (window.fzsUrl ? window.fzsUrl(u) : u);
  if (companion) $("#companionFrame").src = fz("/api/projects/" + encodeURIComponent(appid) + "/preview/index.html");
  const zip = fz("/api/projects/" + encodeURIComponent(appid) + "/export.zip");
  $("#btnExport").href = zip;
  $("#btnExportCode").href = zip;
  $("#previewCaption").textContent = "Live-Display · " + appid;
  $("#projectSwitch").value = appid;
}

function showResult(result) {
  studioApp = result.appid || studioApp;
  const versions = (result.versions || []).slice(-4).map((v) => `<button data-rollback="${escapeHtml(v.version)}">${escapeHtml(v.version)}</button>`).join("");
  addTurn(`<div class="md-body">${window.renderMarkdown ? window.renderMarkdown(result.summary || "Fertig") : escapeHtml(result.summary || "Fertig")}</div><div class="muted small">Live auf Flipper</div><div class="versions">${versions}${versions ? '<button data-rollback="prev">Rollback</button>' : ""}</div>`, "done");
  if (result.banner) $("#providerBanner").classList.remove("hidden");
  openProject(studioApp).catch((e) => toast(e.message, true));
  loadProjects().catch(() => {});
}

function sendAgent(prompt) {
  prompt = (prompt || "").trim();
  if (!prompt) return;
  addTurn("<b>Du</b><div>" + escapeHtml(prompt) + "</div>", "user");
  const params = new URLSearchParams({ prompt });
  if (studioApp) params.set("appid", studioApp);
  streamEvents("/api/agent/stream?" + params.toString(), (ev) => {
    if (ev.type === "result") {
      showResult(ev);
      return;
    }
    if (ev.type === "done" || ev.type === "start") {
      if (ev.banner) $("#providerBanner").classList.remove("hidden");
      return;
    }
    addTurn("<span>" + escapeHtml(stepLabel(ev)) + "</span>" + (ev.type === "plan" ? "<div>" + (window.renderMarkdown ? window.renderMarkdown(ev.text || "") : escapeHtml(ev.text || "")) + "</div>" : ""));
  }).catch(() => {});
}

async function streamEvents(url, onEvent) {
  const res = await fetch(url);
  if (!res.ok || !res.body) throw new Error("Stream nicht verfügbar");
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  const handle = (chunk) => {
    const line = chunk.split("\n").find((l) => l.startsWith("data:"));
    if (line) onEvent(JSON.parse(line.slice(5).trim()));
  };
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      handle(buf.slice(0, idx));
      buf = buf.slice(idx + 2);
    }
  }
  if (buf.trim()) handle(buf);
}

$("#starterChips").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) sendAgent(b.dataset.prompt);
});
$("#composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const el = $("#agentPrompt");
  sendAgent(el.value);
  el.value = "";
});
$("#agentPrompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("#composer").requestSubmit();
  }
});
$("#projectSwitch").onchange = (e) => {
  studioApp = e.target.value;
  if (studioApp) openProject(studioApp);
};

$("#agentTimeline").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-rollback]");
  if (!b || !studioApp) return;
  let version = b.dataset.rollback;
  const versions = (await api("/api/agent/versions?appid=" + encodeURIComponent(studioApp))).versions || [];
  if (version === "prev") {
    if (versions.length < 2) return toast("Keine frühere Version.", true);
    version = versions[versions.length - 2].version;
  }
  const r = await post("/api/agent/rollback", { appid: studioApp, version });
  addTurn("Rollback auf " + escapeHtml(version), "fix");
  showResult({ ...r, summary: "Zurück auf " + version, versions });
});

$("#btnBuild").onclick = async () => {
  if (!studioApp) return toast("Erst eine App beschreiben.", true);
  try {
    const r = await post("/api/fap/build", { appid: studioApp });
    toast(!r.ufbt_installed ? "ufbt fehlt – Quellcode geprüft. Für eine echte .fap: pip install ufbt" : (r.ok ? ".fap gebaut" : "Build fehlgeschlagen: " + (r.output || "")), !r.ok);
  } catch (e) { toast(e.message, true); }
};
$("#btnDeploy").onclick = async () => {
  if (!studioApp) return toast("Erst eine App beschreiben.", true);
  try {
    const r = await post("/api/fap/deploy", { appid: studioApp });
    toast(hardwareConnected ? "Auf Flipper geladen" : "Auf Flipper laden braucht ein verbundenes Gerät. App-Vorschau bleibt auf dem Display.");
    if (r.screen && r.screen.pixels) drawOled($("#studioOled"), r.screen.pixels);
    else refreshScreen();
  } catch (e) { toast(e.message, true); }
};
$("#btnCompanion").onclick = () => $("#companionDrawer").classList.remove("hidden");
$("#btnCompanionClose").onclick = () => $("#companionDrawer").classList.add("hidden");

function renderTree() {
  const names = Object.keys(files);
  $("#fileTree").innerHTML = names.map((n) => `<button data-file="${escapeHtml(n)}" class="${n === currentFile ? "active" : ""}">${escapeHtml(n)}</button>`).join("") || "<span class=muted>Kein Projekt</span>";
}
function showFile(name) {
  currentFile = name;
  $("#editorName").textContent = name;
  $("#editor").value = files[name] || "";
  renderTree();
}
$("#fileTree").addEventListener("click", (e) => {
  const b = e.target.closest("[data-file]");
  if (!b) return;
  files[currentFile] = $("#editor").value;
  showFile(b.dataset.file);
});
$("#btnSavePreview").onclick = async () => {
  if (!studioApp) return toast("Kein Projekt geöffnet.", true);
  files[currentFile] = $("#editor").value;
  try {
    await post("/api/vibecode/save", { appid: studioApp, files });
    if (files["main.c"]) {
      const r = await post("/api/fap/run", { appid: studioApp, source: files["main.c"] });
      if (r.screen) drawOled($("#studioOled"), r.screen.pixels);
    }
    toast("Gespeichert, Live-Display aktualisiert");
  } catch (e) { toast(e.message, true); }
};

async function loadMcp() {
  cfg = await api("/api/mcp/config");
  showCfg(cfgKey);
}
function showCfg(key) {
  cfgKey = key;
  $$("#cfgTabs button").forEach((b) => b.classList.toggle("active", b.dataset.cfg === key));
  if (!cfg) return;
  const value = cfg[key];
  $("#cfgOut").textContent = typeof value === "string" ? value : JSON.stringify(value, null, 2);
}
$("#cfgTabs").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) showCfg(b.dataset.cfg);
});
$("#btnCopyCfg").onclick = () => copyText($("#cfgOut").textContent);

// Eingebaute Blaupunkt-Codes (Flipper-IRDB). Werden sofort gerendert, auch wenn die API nicht antwortet.
const BLAUPUNKT_FALLBACK = [
  ["Power", "Power", "NECext", "7F00", "F50A"], ["Vol_up", "Vol +", "NECext", "7F00", "E11E"],
  ["Vol_dn", "Vol −", "NECext", "7F00", "A05F"], ["Mute", "Mute", "NECext", "7F00", "AF50"],
  ["Ch_next", "Ch +", "NECext", "7F00", "E01F"], ["Ch_prev", "Ch −", "NECext", "7F00", "A35C"],
  ["Source", "Source", "NECext", "7F00", "AC53"], ["Menu", "Menu", "NECext", "7F00", "A857"],
  ["Up", "▲", "NECext", "7F00", "A15E"], ["Left", "◀", "NECext", "7F00", "A45B"],
  ["Ok", "OK", "NECext", "7F00", "A55A"], ["Right", "▶", "NECext", "7F00", "A758"],
  ["Down", "▼", "NECext", "2F10", "A956"], ["Exit", "Back", "NECext", "7F00", "B14E"],
  ["Info", "Info", "NECext", "7F00", "F40B"], ["Dtv", "DTV", "NECext", "7F00", "FE01"],
  ["Radio", "Radio", "NECext", "7F00", "00FF"], ["Usb", "USB", "NECext", "7F00", "FB04"],
  ["Dvd", "DVD", "NECext", "7F00", "FA05"], ["Tv_guide", "Guide", "NECext", "7F00", "BE41"],
].map(([name, label, protocol, address, command]) => ({ name, label, protocol, address, command }));
const IR_LAYOUT = ["Power", "Mute", "Source", "Vol_up", "Vol_dn", "Ch_next", "Ch_prev", "Menu", "Exit",
  "Up", "Left", "Ok", "Right", "Down", "Info", "Dtv", "Radio", "Usb", "Dvd", "Tv_guide"];
let irButtons = BLAUPUNKT_FALLBACK.slice();

function renderIr() {
  const byName = new Map(irButtons.map((b) => [b.name, b]));
  const ordered = IR_LAYOUT.filter((n) => byName.has(n)).map((n) => byName.get(n))
    .concat(irButtons.filter((b) => !IR_LAYOUT.includes(b.name)));
  $("#irRemote").innerHTML = ordered.map((b) =>
    `<button type="button" data-ir="${escapeHtml(b.name)}" class="${b.name === "Power" ? "ir-power" : ""}" title="${escapeHtml(`${b.protocol} ${b.address} ${b.command}`)}">${escapeHtml(b.label || b.name)}</button>`
  ).join("");
}

async function loadIr() {
  renderIr();
  try {
    const data = await api("/api/ir/blaupunkt");
    if (Array.isArray(data.buttons) && data.buttons.length) {
      irButtons = data.buttons;
      renderIr();
    }
  } catch (e) { /* eingebaute Tasten bleiben sichtbar */ }
  updateIrGuard();
}

function irLog(text, kind = "") {
  const log = $("#irLog");
  if (log.querySelector("li.muted")) log.innerHTML = "";
  const li = document.createElement("li");
  li.className = kind;
  const t = new Date().toLocaleTimeString("de-DE");
  li.textContent = `${t} · ${text}`;
  log.prepend(li);
  while (log.children.length > 30) log.lastChild.remove();
}

function flashIr() {
  $("#statusLed").classList.add("ir");
  setTimeout(() => $("#statusLed").classList.remove("ir"), 400);
}

const NO_FLIPPER_MSG = "Kein Flipper verbunden — zuerst oben verbinden, damit echte IR-Signale gesendet werden.";

$("#irRemote").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-ir]");
  if (!b) return;
  const btn = irButtons.find((x) => x.name === b.dataset.ir);
  if (!btn) return;
  const code = `${btn.protocol} ${btn.address} ${btn.command}`;
  if (!hardwareConnected) {
    updateIrGuard();
    $("#irGuard").classList.remove("hidden");
    irLog(`${btn.label || btn.name}: ${code} — nicht gesendet, kein Flipper verbunden`, "fail");
    return;
  }
  flashIr();
  b.classList.add("sent");
  setTimeout(() => b.classList.remove("sent"), 350);
  try {
    const r = await post("/api/ir/send", { protocol: btn.protocol, address: btn.address, command: btn.command });
    if (r.simulated || r.hardware === false) {
      hardwareConnected = false;
      updateIrGuard();
      irLog(`${btn.label || btn.name}: ${code} — nicht gesendet, kein Flipper verbunden`, "fail");
    } else if (r.ok) {
      irLog(`${btn.label || btn.name}: ir tx ${code} — gesendet`, "ok");
    } else {
      irLog(`${btn.label || btn.name}: ir tx ${code} — Fehler: ${r.error || r.output || "unbekannt"}`, "fail");
    }
  } catch (err) {
    irLog(`${btn.label || btn.name}: ir tx ${code} — Fehler: ${err.message}`, "fail");
  }
});

$("#btnIrScan").onclick = async () => {
  if (!hardwareConnected) {
    $("#irGuard").classList.remove("hidden");
    irLog("Power-Code-Scan — nicht gestartet, kein Flipper verbunden", "fail");
    return;
  }
  const btn = $("#btnIrScan");
  btn.disabled = true;
  const codes = [["NECext", "7F00", "F50A"], ["NEC", "04", "08"], ["NECext", "007F", "0AF5"], ["RC5", "00", "0C"]];
  let i = 0;
  const tick = setInterval(() => {
    if (i < codes.length) {
      $("#irScanProgress").textContent = `Sende Power-Code ${i + 1}/4: ${codes[i].join(" ")}`;
      flashIr();
      i++;
    }
  }, 600);
  $("#irScanProgress").textContent = `Sende Power-Code 1/4: ${codes[0].join(" ")}`;
  i = 1;
  flashIr();
  try {
    const r = await post("/api/ir/blaupunkt-scan", { spacing: 0.6 });
    clearInterval(tick);
    if (r.ok === false && r.error_code === "NO_DEVICE") {
      irLog("Power-Code-Scan — " + NO_FLIPPER_MSG, "fail");
      $("#irScanProgress").textContent = "";
    } else {
      (r.results || []).forEach((x) => irLog(`Scan ${x.index}/4 (${x.label}): ${x.sent} — ${x.ok ? "gesendet" : "Fehler"}`, x.ok ? "ok" : "fail"));
      $("#irScanProgress").textContent = "Scan fertig. Hat der Fernseher reagiert, passt der zuletzt gesendete Code, bevor er reagierte.";
    }
  } catch (e) {
    clearInterval(tick);
    irLog("Power-Code-Scan — Fehler: " + e.message, "fail");
    $("#irScanProgress").textContent = "";
  } finally {
    btn.disabled = false;
  }
};

$("#btnIrSave").onclick = async () => {
  if (!hardwareConnected) {
    $("#irGuard").classList.remove("hidden");
    irLog("Auf Flipper-SD speichern — nicht möglich, kein Flipper verbunden", "fail");
    return;
  }
  try {
    const r = await post("/api/ir/blaupunkt-save", {});
    if (r.ok) {
      irLog(`Gespeichert: ${r.path} (${(r.signals || []).length} Signale)`, "ok");
      loadSd("/ext/infrared");
    } else irLog("Speichern fehlgeschlagen: " + (r.error || ""), "fail");
  } catch (e) { irLog("Speichern fehlgeschlagen: " + e.message, "fail"); }
};

let sdOpenFile = null;
let sdOpenBinary = false;

function sdGuard() {
  if (hardwareConnected) return true;
  $("#sdList").innerHTML = "<span class=muted>Kein Flipper verbunden — die SD-Karte ist erst nach dem Verbinden sichtbar.</span>";
  return false;
}

async function loadSd(path) {
  $("#sdPath").value = path;
  if (!sdGuard()) return;
  try {
    const data = await api("/api/storage?path=" + encodeURIComponent(path));
    const entries = data.entries || [];
    $("#sdList").innerHTML = entries.map((en) => {
      const name = en.name || en;
      const full = (path.replace(/\/$/, "") + "/" + name);
      const dir = en.type === "dir" || en.is_dir;
      const size = !dir && en.size ? `<small class=muted> ${en.size} B</small>` : "";
      return `<div class="sd-row"><button data-sd="${escapeHtml(full)}" data-dir="${dir ? "1" : "0"}">${dir ? "📁" : "📄"} ${escapeHtml(name)}${size}</button></div>`;
    }).join("") || "<span class=muted>Leer</span>";
  } catch (e) { $("#sdList").textContent = e.message; }
}

async function openSdFile(path) {
  const r = await api("/api/storage/read?path=" + encodeURIComponent(path));
  sdOpenFile = path;
  sdOpenBinary = r.encoding === "base64";
  $("#sdFileName").textContent = path + (sdOpenBinary ? " (Binärdatei)" : "");
  const ta = $("#sdOut");
  ta.value = sdOpenBinary ? "[Binärdatei, " + r.size + " Byte — Download möglich]" : (r.text || "");
  ta.readOnly = sdOpenBinary;
  ta.dataset.b64 = sdOpenBinary ? (r.base64 || "") : "";
  $("#btnSdSave").disabled = sdOpenBinary;
  $("#btnSdDownload").disabled = false;
  $("#btnSdDelete").disabled = false;
}

$("#btnSd").onclick = () => loadSd($("#sdPath").value.trim() || "/ext");
$("#sdList").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-sd]");
  if (!b) return;
  if (b.dataset.dir === "1") return loadSd(b.dataset.sd);
  try { await openSdFile(b.dataset.sd); } catch (err) { toast(err.message, true); }
});
$("#sdPath").addEventListener("keydown", (e) => { if (e.key === "Enter") loadSd($("#sdPath").value.trim() || "/ext"); });

$("#cliRun").onclick = async () => {
  const command = $("#cliInput").value.trim();
  if (!command) return;
  try {
    const r = await post("/api/cli", { command });
    $("#cliOut").textContent = r.output || "";
  } catch (e) { $("#cliOut").textContent = e.message; }
};
$("#cliInput").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#cliRun").click(); });

const PROV_META = {
  xai: { mono: "xAI", env: "XAI_API_KEY" },
  openai: { mono: "GPT", env: "OPENAI_API_KEY" },
  openrouter: { mono: "OR", env: "OPENROUTER_API_KEY" },
  huggingface: { mono: "HF", env: "HF_TOKEN" },
  google: { mono: "GEM", env: "GEMINI_API_KEY" },
  anthropic: { mono: "CL", env: "ANTHROPIC_API_KEY" },
  ollama: { mono: "OL", env: "" },
  custom: { mono: "+", env: "" },
};
const PROV_ORDER = ["xai", "openai", "openrouter", "huggingface", "google", "anthropic", "ollama"];
const CLI_IDS = ["opencode", "claude_cli", "codex_cli", "grok_cli"];

function provStatus(p, active) {
  if (p.id === active) return ["AKTIV", "active"];
  if (p.configured) return ["BEREIT", "ready"];
  return [p.kind === "cli" ? "NICHT INSTALLIERT" : "NICHT EINGERICHTET", "off"];
}

function keyField(p) {
  const ph = p.key_masked ? `${p.key_masked} (gespeichert${p.key_source === "env" ? ", aus Umgebung" : ""})` : `${(PROV_META[p.id] || {}).env || "API-Key"} einfügen`;
  return `<label class="fld"><span>API-Key</span><span class="keywrap"><input type="password" autocomplete="off" spellcheck="false" placeholder="${escapeHtml(ph)}" data-pkey="${p.id}"><button type="button" class="eye" data-eye="${p.id}" aria-label="Key anzeigen">◉</button></span></label>`;
}

function modelField(p) {
  const list = (p.models || []).map((m) => `<option value="${escapeHtml(m)}"></option>`).join("");
  return `<label class="fld"><span>Modell</span><input list="models-${p.id}" placeholder="Modellname" value="${escapeHtml(p.model || "")}" data-model="${p.id}" spellcheck="false"><datalist id="models-${p.id}">${list}</datalist></label>`;
}

function providerCard(p, active) {
  const [st, cls] = provStatus(p, active);
  const meta = PROV_META[p.id] || { mono: p.label.slice(0, 2).toUpperCase() };
  const isCustom = p.id === "custom";
  const title = isCustom ? "Eigenen Anbieter hinzufügen" : p.label;
  const sub = isCustom ? "OpenAI-kompatibler Endpunkt" : (p.kind === "ollama" ? "Lokal, kein Key nötig" : meta.env);
  let fields = "";
  if (isCustom) {
    fields += `<label class="fld"><span>Name</span><input placeholder="z. B. Mein LLM-Server" value="${escapeHtml(p.custom_label || "")}" data-label="custom"></label>`;
    fields += `<label class="fld"><span>Base URL</span><input placeholder="https://server.example/v1" value="${escapeHtml(p.base_url || "")}" data-url="custom" spellcheck="false"></label>`;
    fields += keyField(p);
    fields += modelField(p);
  } else if (p.kind === "ollama") {
    fields += `<label class="fld"><span>Base URL</span><input value="${escapeHtml(p.base_url || "")}" data-url="ollama" spellcheck="false"></label>`;
    fields += modelField(p);
  } else {
    fields += keyField(p);
    fields += modelField(p);
  }
  const saved = !!p.key_masked && p.key_source === "config";
  return `<article class="prov-tile ${p.id === active ? "is-active" : ""} ${isCustom ? "is-custom" : ""}" data-prov="${p.id}">
    <div class="tile-top"><span class="mono">${escapeHtml(meta.mono)}</span><div class="tile-name"><b>${escapeHtml(title)}</b><small>${escapeHtml(sub)}</small></div><span class="spill ${cls}">${st}</span></div>
    <div class="tile-fields">${fields}</div>
    <div class="tile-actions">
      <button class="primary" data-save="${p.id}">Speichern &amp; Aktivieren</button>
      <button data-test="${p.id}">Testen</button><button data-models="${p.id}">Modelle laden</button>
      ${saved ? `<button class="danger" data-clear="${p.id}">Key löschen</button>` : ""}
    </div>
    <div class="tile-result" id="test-${p.id}"></div>
  </article>`;
}

function cliCard(list, active) {
  const rows = list.map((p) => {
    const [st, cls] = provStatus(p, active);
    return `<div class="cli-row"><div><b>${escapeHtml(p.label.replace(/ \(.*\)$/, ""))}</b><small>${escapeHtml(p.installed ? "gefunden: " + (p.path || "") : "nicht im PATH")}</small></div><span class="spill ${cls}">${st}</span>${p.installed && p.id !== active ? `<button data-use="${p.id}">Aktivieren</button>` : ""}</div>`;
  }).join("");
  return `<article class="prov-tile cli-tile"><div class="tile-top"><span class="mono">CLI</span><div class="tile-name"><b>Abo-CLIs</b><small>OpenCode · Claude Code · Codex · Grok CLI</small></div></div><div class="cli-list">${rows}</div><div class="tile-actions"><button data-redetect>Neu erkennen</button></div></article>`;
}

async function loadProviders() {
  const data = await api("/api/providers");
  const active = data.active;
  const all = data.providers || [];
  const item = all.find((p) => p.id === active);
  $("#provBadge").textContent = item ? "KI: " + item.label.toUpperCase() : "KI: ANBIETER WÄHLEN";
  $("#provDot").classList.toggle("on", !!item);
  $("#provActive").textContent = "Aktiver Anbieter: " + (item ? item.label : "keiner");
  $("#providerBanner").classList.toggle("hidden", !!active);
  const byId = Object.fromEntries(all.map((p) => [p.id, p]));
  const cards = PROV_ORDER.filter((id) => byId[id]).map((id) => providerCard(byId[id], active));
  cards.push(cliCard(CLI_IDS.filter((id) => byId[id]).map((id) => byId[id]), active));
  if (byId.custom) cards.push(providerCard(byId.custom, active));
  $("#provGrid").innerHTML = cards.join("");
  return data;
}

$("#btnProviders").onclick = () => setView("providers");
$("#btnBannerConnect").onclick = () => setView("providers");

$("#provGrid").addEventListener("click", async (e) => {
  const eye = e.target.closest("[data-eye]");
  if (eye) {
    const inp = document.querySelector(`[data-pkey="${eye.dataset.eye}"]`);
    inp.type = inp.type === "password" ? "text" : "password";
    return;
  }
  const save = e.target.closest("[data-save]");
  const use = e.target.closest("[data-use]");
  const test = e.target.closest("[data-test]");
  const clear = e.target.closest("[data-clear]");
  const redetect = e.target.closest("[data-redetect]");
  const fetchMod = e.target.closest("[data-models]");
  try {
    if (save) {
      const id = save.dataset.save;
      const q = (attr) => document.querySelector(`[data-${attr}="${id}"]`);
      const keyEl = q("pkey"), modelEl = q("model"), urlEl = q("url"), labelEl = q("label");
      const body = { id };
      if (modelEl) body.model = modelEl.value.trim();
      if (keyEl && keyEl.value.trim()) body.api_key = keyEl.value.trim();
      if (urlEl) body.base_url = urlEl.value.trim();
      if (labelEl) body.label = labelEl.value.trim();
      await post("/api/providers/update", body);
      const act = await post("/api/providers/active", { id });
      toast(act.configured ? "Gespeichert und aktiviert" : "Gespeichert, aber noch nicht vollständig eingerichtet", !act.configured);
      await loadProviders();
    }
    if (use) {
      await post("/api/providers/active", { id: use.dataset.use });
      toast("Anbieter aktiv");
      await loadProviders();
    }
    if (clear) {
      await post("/api/providers/update", { id: clear.dataset.clear, clear_key: true });
      toast("Key gelöscht");
      await loadProviders();
    }
    if (redetect) { await loadProviders(); toast("CLIs neu erkannt"); }
    if (test) {
      const id = test.dataset.test;
      const out = $("#test-" + id);
      out.className = "tile-result";
      out.textContent = "Teste …";
      const r = await post("/api/providers/test", { id });
      out.className = "tile-result " + (r.ok ? "ok" : "fail");
      out.textContent = (r.ok ? "✓ Verbunden · " : "✕ Nicht bereit · ") + (r.detail || "");
    }
    if (fetchMod) {
      const id = fetchMod.dataset.models;
      const out = $("#test-" + id);
      out.className = "tile-result";
      out.textContent = "Lade Modellliste …";
      const r = await api("/api/providers/models?id=" + encodeURIComponent(id));
      const dl = $("#models-" + id);
      if (dl && Array.isArray(r.models) && r.models.length) {
        dl.innerHTML = r.models.map((m) => '<option value="' + escapeHtml(m) + '"></option>').join("");
      }
      out.className = "tile-result " + (r.ok ? "ok" : "fail");
      out.textContent = r.ok ? ("✓ " + r.models.length + " Modelle live geladen") : ("✕ " + (r.error || "Konnte Modelle nicht laden"));
    }
  } catch (err) { toast(err.message, true); }
});

refreshStatus().catch((e) => toast(e.message, true));
refreshScreen().catch(() => {});
loadProviders().catch(() => {});
loadProjects().catch(() => {});

// ===================== Finalisierung: Gerät, IR-Bibliothek, Werkzeuge, Projekte =====================

function fmtBytes(n) {
  if (n === null || n === undefined) return "—";
  if (n >= 1024 ** 3) return (n / 1024 ** 3).toFixed(1) + " GB";
  if (n >= 1024 ** 2) return (n / 1024 ** 2).toFixed(1) + " MB";
  if (n >= 1024) return (n / 1024).toFixed(0) + " KB";
  return n + " B";
}

function renderTelemetry(t) {
  const hud = $("#hudTelemetry");
  if (!t || !t.ok) {
    ["#teleFw", "#teleBat", "#teleSd", "#telePort"].forEach((s) => { $(s).textContent = "—"; });
    hud.textContent = hardwareConnected ? "Gerät verbunden" : "Kein Gerät verbunden";
    hud.classList.toggle("on", hardwareConnected);
    return;
  }
  const fw = [t.firmware, t.version].filter(Boolean).join(" ") || "—";
  $("#teleFw").textContent = fw;
  $("#teleBat").textContent = t.battery_percent === null || t.battery_percent === undefined ? "—" : t.battery_percent + " %";
  $("#teleSd").textContent = t.sd_present ? (t.sd_free_bytes !== null ? fmtBytes(t.sd_free_bytes) + " frei" : "OK") : "nicht erkannt";
  $("#telePort").textContent = t.port || "—";
  hud.textContent = [t.name, fw, t.battery_percent !== null && t.battery_percent !== undefined ? "Akku " + t.battery_percent + " %" : "", t.sd_free_bytes ? "SD " + fmtBytes(t.sd_free_bytes) + " frei" : ""].filter(Boolean).join(" · ");
  hud.classList.add("on");
}

async function loadTelemetry() {
  if (!hardwareConnected) { renderTelemetry(null); return null; }
  try {
    const t = await api("/api/device/telemetry");
    renderTelemetry(t);
    return t;
  } catch (e) { renderTelemetry(null); return null; }
}

$("#btnTelemetry").onclick = async () => {
  if (!hardwareConnected) return toast("Kein Flipper verbunden.", true);
  const t = await loadTelemetry();
  toast(t && t.ok ? "Gerätestatus aktualisiert" : "Gerätestatus nicht lesbar", !(t && t.ok));
};

$("#displayMode").addEventListener("click", (e) => {
  const b = e.target.closest("[data-display]");
  if (!b) return;
  if (b.dataset.display === "device" && !hardwareConnected) return toast("Live vom Gerät braucht einen verbundenen Flipper.", true);
  setDisplayMode(b.dataset.display);
});

$("#btnScreenshot").onclick = async () => {
  if (!hardwareConnected) return toast("Screenshot braucht einen verbundenen Flipper.", true);
  try {
    const r = await api("/api/device/screenshot");
    if (!r.ok) return toast(r.error || "Screenshot fehlgeschlagen", true);
    setView("studio");
    setDisplayMode("device");
    drawOled($("#studioOled"), r.pixels);
    toast("Screenshot vom Gerät geladen");
  } catch (e) { toast(e.message, true); }
};

$("#btnReboot").onclick = async () => {
  if (!hardwareConnected) return toast("Kein Flipper verbunden.", true);
  if (!confirm("Flipper jetzt neu starten?")) return;
  try {
    const r = await post("/api/device/reboot", { confirm: true });
    toast(r.ok ? "Flipper startet neu" : (r.error || "Neustart fehlgeschlagen"), !r.ok);
    await refreshStatus();
  } catch (e) { toast(e.message, true); }
};

// Status regelmäßig aktualisieren: erkennt Abziehen und Auto-Reconnect.
setInterval(() => {
  if (!$("#autoReconnect").checked) return;
  refreshStatus().catch(() => {});
}, 4000);

// ---------- IR-Bibliothek ----------
let learned = [];
let activeRemote = "blaupunkt";

async function loadRemoteList() {
  const sel = $("#remoteSelect");
  try {
    const lib = await api("/api/ir/library");
    const opts = ['<option value="blaupunkt">Blaupunkt TV (eingebaut)</option>'];
    (lib.files || []).filter((f) => !/Blaupunkt_TV\.ir$/i.test(f) || activeRemote === f).forEach((f) => {
      opts.push(`<option value="${escapeHtml(f)}">${escapeHtml(f.split("/").pop())} (SD)</option>`);
    });
    sel.innerHTML = opts.join("");
    sel.value = activeRemote;
    if (sel.value !== activeRemote) { activeRemote = "blaupunkt"; sel.value = "blaupunkt"; }
  } catch (e) { /* eingebaute Liste bleibt */ }
}

async function selectRemote(value) {
  activeRemote = value || "blaupunkt";
  if (activeRemote === "blaupunkt") { await loadIr(); return; }
  try {
    const r = await api("/api/ir/file?file=" + encodeURIComponent(activeRemote));
    irButtons = (r.buttons || []).filter((b) => !b.raw);
    const raw = (r.buttons || []).filter((b) => b.raw).length;
    renderIr();
    if (raw) irLog(`${raw} RAW-Signal(e) in ${activeRemote} können nur am Flipper gesendet werden.`);
  } catch (e) { toast(e.message, true); }
}

$("#remoteSelect").onchange = (e) => selectRemote(e.target.value);
$("#btnRemoteRefresh").onclick = async () => { await loadRemoteList(); toast("Fernbedienungen aktualisiert"); };

function renderLearned() {
  const list = $("#learnedList");
  if (!learned.length) {
    list.innerHTML = '<li class="muted">Noch kein Signal empfangen. Flipper auf die Fernbedienung richten und Taste drücken.</li>';
    return;
  }
  list.innerHTML = learned.map((s, i) =>
    `<li class="ok">${escapeHtml(s.name)}: ${escapeHtml(s.protocol)} ${escapeHtml(s.address)} ${escapeHtml(s.command)}<button data-learned="${i}">Senden</button></li>`).join("");
}

$("#learnedList").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-learned]");
  if (!b) return;
  const s = learned[Number(b.dataset.learned)];
  if (!hardwareConnected) return irLog("Gelerntes Signal — nicht gesendet, kein Flipper verbunden", "fail");
  try {
    const r = await post("/api/ir/send", { protocol: s.protocol, address: s.address, command: s.command });
    irLog(`${s.name}: ir tx ${s.protocol} ${s.address} ${s.command} — ${r.ok && r.hardware !== false ? "gesendet" : "nicht gesendet"}`, r.ok && r.hardware !== false ? "ok" : "fail");
  } catch (err) { irLog("Fehler: " + err.message, "fail"); }
});

$("#btnIrLearn").onclick = async () => {
  if (!hardwareConnected) {
    $("#irGuard").classList.remove("hidden");
    irLog("Signal empfangen — nicht möglich, kein Flipper verbunden", "fail");
    return;
  }
  const btn = $("#btnIrLearn");
  btn.disabled = true;
  btn.textContent = "Empfange …";
  try {
    const r = await post("/api/ir/receive", { seconds: 5 });
    if (r.simulated) {
      irLog("Signal empfangen — kein Flipper verbunden", "fail");
    } else {
      const sigs = r.signals || [];
      const base = ($("#learnName").value.trim() || "Signal");
      sigs.forEach((s, i) => learned.push({ ...s, name: sigs.length > 1 ? `${base}_${learned.length + 1}` : base }));
      renderLearned();
      irLog(sigs.length ? `${sigs.length} Signal(e) empfangen` : "Kein IR-Signal empfangen (Zeit abgelaufen)", sigs.length ? "ok" : "fail");
    }
  } catch (e) { irLog("Empfang fehlgeschlagen: " + e.message, "fail"); }
  finally { btn.disabled = false; btn.textContent = "Signal empfangen (5 s)"; }
};

$("#btnIrLearnSave").onclick = async () => {
  if (!hardwareConnected) return irLog("Speichern — nicht möglich, kein Flipper verbunden", "fail");
  if (!learned.length) return toast("Erst ein Signal empfangen.", true);
  try {
    const r = await post("/api/ir/save", { filename: $("#learnFile").value.trim() || "Gelernt", signals: learned });
    irLog(`Gespeichert: ${r.path} (${(r.signals || []).length} Signale)`, "ok");
    await loadRemoteList();
    loadSd("/ext/infrared");
  } catch (e) { irLog("Speichern fehlgeschlagen: " + e.message, "fail"); }
};

$("#irUpload").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  if (!f) return;
  if (!hardwareConnected) return irLog("Hochladen — nicht möglich, kein Flipper verbunden", "fail");
  try {
    const content = await f.text();
    const r = await post("/api/ir/save", { filename: f.name, content });
    irLog(`Hochgeladen: ${r.path} (${(r.signals || []).length} Signale)`, "ok");
    await loadRemoteList();
  } catch (err) { irLog("Hochladen fehlgeschlagen: " + err.message, "fail"); }
};

$("#btnIrDeployBlaupunkt").onclick = () => $("#btnIrSave").click();

// ---------- Werkzeuge ----------
function toolOut(data) {
  const el = $("#toolOut");
  if (typeof data === "string") { el.textContent = data; return; }
  if (data && data.raw_output) { el.textContent = data.raw_output + (data.saved ? "\nGespeichert: " + data.saved : ""); return; }
  el.textContent = JSON.stringify(data, null, 2);
}

function needHw() {
  if (hardwareConnected) return true;
  toolOut("Kein Flipper verbunden — zuerst unter „1. Gerät verbinden & Diagnose“ verbinden.");
  return false;
}

$("#toolTabs").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tool]");
  if (!b) return;
  $$("#toolTabs button").forEach((x) => x.classList.toggle("active", x === b));
  $$(".tool").forEach((t) => t.classList.toggle("active", t.id === "tool-" + b.dataset.tool));
  if (b.dataset.tool === "nfc") refreshNfcFiles();
  if (b.dataset.tool === "subghz") refreshSubFiles();
});

async function listDir(path, ext) {
  if (!hardwareConnected) return [];
  try {
    const d = await api("/api/storage?path=" + encodeURIComponent(path));
    return (d.entries || []).map((e) => e.name || e).filter((n) => n.toLowerCase().endsWith(ext)).map((n) => path + "/" + n);
  } catch (e) { return []; }
}

function fillSelect(sel, files, placeholder) {
  sel.innerHTML = `<option value="">${placeholder}</option>` + files.map((f) => `<option value="${escapeHtml(f)}">${escapeHtml(f.split("/").pop())}</option>`).join("");
}

async function refreshNfcFiles() { fillSelect($("#nfcFileSelect"), await listDir("/ext/nfc", ".nfc"), "Gespeicherte .nfc-Datei wählen"); }
async function refreshSubFiles() { fillSelect($("#subFileSelect"), await listDir("/ext/subghz", ".sub"), "Gespeicherte .sub-Datei wählen"); }
$("#btnNfcRefresh").onclick = refreshNfcFiles;
$("#btnSubRefresh").onclick = refreshSubFiles;

async function toolCall(fn) {
  if (!needHw()) return;
  try { toolOut(await fn()); } catch (e) { toolOut("Fehler: " + e.message); }
}

$("#btnNfcRead").onclick = () => toolCall(async () => {
  const save = $("#nfcSaveAs").value.trim();
  const r = await post("/api/nfc/read", save ? { save_as: save } : {});
  refreshNfcFiles();
  return r;
});
$("#btnRfidRead").onclick = () => toolCall(() => post("/api/rfid/read", { seconds: 5 }));
$("#btnNfcEmulate").onclick = () => toolCall(() => {
  const f = $("#nfcFileSelect").value;
  if (!f) throw new Error("Erst eine .nfc-Datei wählen.");
  return post("/api/nfc/emulate", { file: f, seconds: 5 });
});
$("#btnNfcShow").onclick = () => toolCall(async () => {
  const f = $("#nfcFileSelect").value;
  if (!f) throw new Error("Erst eine .nfc-Datei wählen.");
  const r = await api("/api/storage/read?path=" + encodeURIComponent(f));
  return r.text || r.base64 || "";
});

$("#btnSubRx").onclick = () => toolCall(() => post("/api/subghz/scan", { frequency: Number($("#subFreq").value), seconds: 5 }));
$("#btnSubTx").onclick = () => toolCall(() => post("/api/subghz/tx", {
  key: $("#subKey").value.trim(), frequency: Number($("#subFreq").value), confirm_legal: $("#subLegal").checked,
}));
$("#btnSubTxFile").onclick = () => toolCall(() => {
  const f = $("#subFileSelect").value;
  if (!f) throw new Error("Erst eine .sub-Datei wählen.");
  return post("/api/subghz/tx", { file: f, confirm_legal: $("#subLegal").checked });
});

async function gpio(action, value) {
  return toolCall(() => post("/api/gpio", { action, pin: $("#gpioPin").value, value }));
}
$("#btnGpioRead").onclick = () => gpio("read");
$("#btnGpioHigh").onclick = async () => { await gpio("mode", 1); gpio("set", 1); };
$("#btnGpioLow").onclick = async () => { await gpio("mode", 1); gpio("set", 0); };
$("#btnGpio5vOn").onclick = () => gpio("power5v", 1);
$("#btnGpio5vOff").onclick = () => gpio("power5v", 0);

$("#btnEspPlan").onclick = async () => {
  try { toolOut(await post("/api/esp32/plan", { firmware: $("#espFirmware").value, port: $("#espPort").value.trim() || "/dev/ttyUSB0" })); }
  catch (e) { toolOut("Fehler: " + e.message); }
};
$("#btnEspUart").onclick = () => toolCall(() => post("/api/esp32/uart", { text: $("#espText").value }));
$("#btnBadusb").onclick = () => toolCall(() => {
  const script = $("#badusbScript").value;
  if (!script.trim()) throw new Error("BadUSB-Skript ist leer.");
  return post("/api/badusb/deploy", { filename: $("#badusbName").value.trim() || "script", script });
});
$("#btnFwCheck").onclick = async () => {
  toolOut("Prüfe Firmware-Releases …");
  try {
    const r = await post("/api/firmware/check", { channel: "all" });
    const rel = r.releases || {};
    const lines = Object.entries(rel).map(([k, v]) => `${k}: ${v.version || v.tag || v.name || v.error || "?"}`);
    toolOut((lines.join("\n") || JSON.stringify(r, null, 2)) + (r.note ? "\n\n" + r.note : ""));
  } catch (e) { toolOut("Fehler: " + e.message); }
};

// ---------- SD-Aktionen ----------
$("#btnSdUp").onclick = () => {
  const p = ($("#sdPath").value.trim() || "/ext").replace(/\/+$/, "");
  const up = p.split("/").slice(0, -1).join("/") || "/ext";
  loadSd(up.startsWith("/ext") ? up : "/ext");
};
$("#btnSdMkdir").onclick = async () => {
  if (!needHw()) return;
  const name = prompt("Name des neuen Ordners:");
  if (!name) return;
  const base = ($("#sdPath").value.trim() || "/ext").replace(/\/+$/, "");
  try { await post("/api/storage/mkdir", { path: base + "/" + name }); loadSd(base); }
  catch (e) { toast(e.message, true); }
};
$("#sdUpload").onchange = async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  if (!f || !needHw()) return;
  const base = ($("#sdPath").value.trim() || "/ext").replace(/\/+$/, "");
  const buf = new Uint8Array(await f.arrayBuffer());
  let bin = "";
  for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
  try {
    const r = await post("/api/storage/write", { path: base + "/" + f.name, base64_content: btoa(bin) });
    toast(`Hochgeladen: ${r.path} (${r.written} Byte)`);
    loadSd(base);
  } catch (err) { toast(err.message, true); }
};
$("#btnSdSave").onclick = async () => {
  if (!sdOpenFile || sdOpenBinary) return;
  try {
    const r = await post("/api/storage/write", { path: sdOpenFile, content: $("#sdOut").value });
    toast(`Gespeichert: ${r.path}`);
  } catch (e) { toast(e.message, true); }
};
$("#btnSdDownload").onclick = () => {
  if (!sdOpenFile) return;
  const ta = $("#sdOut");
  const blob = sdOpenBinary
    ? new Blob([Uint8Array.from(atob(ta.dataset.b64 || ""), (c) => c.charCodeAt(0))])
    : new Blob([ta.value], { type: "text/plain" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = sdOpenFile.split("/").pop();
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};
$("#btnSdDelete").onclick = async () => {
  if (!sdOpenFile || !confirm(`${sdOpenFile} wirklich löschen?`)) return;
  try {
    await post("/api/storage/delete", { path: sdOpenFile, recursive: false });
    toast("Gelöscht: " + sdOpenFile);
    sdOpenFile = null;
    $("#sdFileName").textContent = "Keine Datei geöffnet";
    $("#sdOut").value = "";
    ["#btnSdSave", "#btnSdDownload", "#btnSdDelete"].forEach((s) => { $(s).disabled = true; });
    loadSd($("#sdPath").value || "/ext");
  } catch (e) { toast(e.message, true); }
};

// ---------- Projekte umbenennen / löschen ----------
async function renameCurrentProject() {
  const appid = $("#projectSwitch").value || studioApp;
  if (!appid) return toast("Kein Projekt ausgewählt.", true);
  const name = prompt("Neuer Projektname:", appid);
  if (!name) return;
  try {
    const r = await post("/api/projects/rename", { appid, name });
    studioApp = r.appid;
    await loadProjects();
    await openProject(r.appid);
    toast("Umbenannt in " + r.appid);
  } catch (e) { toast(e.message, true); }
}
async function deleteCurrentProject() {
  const appid = $("#projectSwitch").value || studioApp;
  if (!appid) return toast("Kein Projekt ausgewählt.", true);
  if (!confirm(`Projekt "${appid}" wirklich löschen?`)) return;
  try {
    await post("/api/projects/delete", { appid });
    studioApp = "";
    files = {};
    renderTree();
    $("#editor").value = "";
    $("#projectSwitch").value = "";
    await loadProjects();
    toast("Projekt gelöscht");
  } catch (e) { toast(e.message, true); }
}
$("#btnProjectRename").onclick = $("#btnProjectRenameCode").onclick = renameCurrentProject;
$("#btnProjectDelete").onclick = $("#btnProjectDeleteCode").onclick = deleteCurrentProject;

// Fernbedienungsliste beim Öffnen des Geräte-Tabs
$("#views").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b && b.dataset.view === "device") { loadRemoteList(); if (hardwareConnected) loadTelemetry(); }
});
