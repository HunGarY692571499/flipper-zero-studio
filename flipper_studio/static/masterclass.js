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
  if (name === "code") { loadProjects(); loadMcp(); if (studioApp) openProject(studioApp); }
}

$("#views").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) setView(b.dataset.view);
});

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
  $("#connLabel").textContent = hardwareConnected ? "Verbunden: " + name : "Gerät verbinden";
  $("#statusLed").classList.toggle("on", hardwareConnected);
  const summary = hardwareConnected ? `Verbunden: ${name}${d.port ? " (" + d.port + ")" : ""}` : "Nicht verbunden";
  $("#deviceSummary").textContent = summary;
  $("#connectState").textContent = summary;
  const fw = [d.firmware, d.version].filter(Boolean).join(" ");
  const sub = hardwareConnected ? (fw ? "Firmware: " + fw : "Flipper antwortet über die CLI.") : "Noch kein Flipper verbunden.";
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

async function pressKey(key, hardware) {
  pressVisual(key);
  try {
    if (hardware && hardwareConnected) {
      await post("/api/hardware/input", { key });
      return;
    }
    const scr = await post("/api/input", { key });
    drawOled($("#studioOled"), scr.pixels);
  } catch (e) { toast(e.message, true); }
}

$("#flipper").addEventListener("click", (e) => {
  const b = e.target.closest("[data-key]");
  if (b) pressKey(b.dataset.key, false);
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
  if (companion) $("#companionFrame").src = "/api/projects/" + encodeURIComponent(appid) + "/preview/index.html";
  const zip = "/api/projects/" + encodeURIComponent(appid) + "/export.zip";
  $("#btnExport").href = zip;
  $("#btnExportCode").href = zip;
  $("#previewCaption").textContent = "Live-Display · " + appid;
  $("#projectSwitch").value = appid;
}

function showResult(result) {
  studioApp = result.appid || studioApp;
  const versions = (result.versions || []).slice(-4).map((v) => `<button data-rollback="${escapeHtml(v.version)}">${escapeHtml(v.version)}</button>`).join("");
  addTurn(`<b>${escapeHtml(result.summary || "Fertig")}</b><div>Live auf Flipper</div><div class="versions">${versions}${versions ? '<button data-rollback="prev">Rollback</button>' : ""}</div>`, "done");
  if (result.banner) $("#providerBanner").classList.remove("hidden");
  openProject(studioApp).catch((e) => toast(e.message, true));
  loadProjects().catch(() => {});
}

function sendAgent(prompt) {
  prompt = (prompt || "").trim();
  if (!prompt) return;
  addTurn("<b>Du</b><div>" + escapeHtml(prompt) + "</div>", "user");
  const params = new URLSearchParams({ prompt });
  if (studioApp && $("#projectSwitch").value) params.set("appid", studioApp);
  const es = new EventSource("/api/agent/stream?" + params.toString());
  es.onmessage = (msg) => {
    const ev = JSON.parse(msg.data);
    if (ev.type === "result") {
      showResult(ev);
      es.close();
      return;
    }
    if (ev.type === "done" || ev.type === "start") {
      if (ev.banner) $("#providerBanner").classList.remove("hidden");
      return;
    }
    addTurn("<span>" + escapeHtml(stepLabel(ev)) + "</span>" + (ev.type === "plan" ? "<div>" + escapeHtml(ev.text || "") + "</div>" : ""));
  };
  es.onerror = () => es.close();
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
    toast(r.ok ? ".fap gebaut" : "Build geprüft" + (r.ufbt_installed ? "" : ", ufbt nicht installiert"));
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

async function loadSd(path) {
  $("#sdPath").value = path;
  try {
    const data = await api("/api/storage?path=" + encodeURIComponent(path));
    const entries = data.entries || [];
    $("#sdList").innerHTML = entries.map((en) => {
      const name = en.name || en;
      const full = (path.replace(/\/$/, "") + "/" + name);
      const dir = en.type === "dir" || en.is_dir;
      return `<button data-sd="${escapeHtml(full)}" data-dir="${dir ? "1" : "0"}">${dir ? "📁" : "📄"} ${escapeHtml(name)}</button>`;
    }).join("") || "<span class=muted>Leer</span>";
  } catch (e) { $("#sdList").textContent = e.message; }
}
$("#btnSd").onclick = () => loadSd($("#sdPath").value.trim() || "/ext");
$("#sdList").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-sd]");
  if (!b) return;
  if (b.dataset.dir === "1") return loadSd(b.dataset.sd);
  try {
    const r = await api("/api/storage/read?path=" + encodeURIComponent(b.dataset.sd));
    $("#sdOut").textContent = r.text || r.base64 || "";
  } catch (err) { $("#sdOut").textContent = err.message; }
});

$("#cliRun").onclick = async () => {
  const command = $("#cliInput").value.trim();
  if (!command) return;
  try {
    const r = await post("/api/cli", { command });
    $("#cliOut").textContent = r.output || "";
  } catch (e) { $("#cliOut").textContent = e.message; }
};
$("#cliInput").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#cliRun").click(); });

async function loadProviders() {
  const data = await api("/api/providers");
  const active = data.active;
  const item = (data.providers || []).find((p) => p.id === active);
  $("#btnProviders").textContent = item ? "KI: " + item.label : "KI-Anbieter";
  $("#provActive").textContent = "Aktiver Anbieter: " + (item ? item.label : "keiner");
  $("#providerBanner").classList.toggle("hidden", !!active);
  $("#provList").innerHTML = (data.providers || []).map((p) => {
    const status = p.configured ? "bereit" : (p.kind === "cli" ? "nicht installiert" : "nicht verbunden");
    const keyInfo = p.key_masked ? "Schlüssel " + p.key_masked : (p.kind === "cli" ? (p.installed ? "CLI gefunden" : "CLI nicht im PATH") : "kein Schlüssel");
    return `<div class="prov-row ${p.id === active ? "active" : ""}">
      <b>${escapeHtml(p.label)}</b>
      <span class="muted">${escapeHtml(status)} · ${escapeHtml(keyInfo)}</span>
      ${p.kind === "cli" ? "" : `<input type="password" autocomplete="off" placeholder="API-Schlüssel" data-pkey="${p.id}">`}
      <input placeholder="Modell" value="${escapeHtml(p.model || "")}" data-model="${p.id}">
      ${p.id === "custom" ? `<input placeholder="Basis-URL" value="${escapeHtml(p.base_url || "")}" data-url="${p.id}">` : ""}
      <div class="prov-actions">
        <button data-save="${p.id}">Speichern</button>
        <button data-use="${p.id}">Verwenden</button>
        <button data-test="${p.id}">Verbindung testen</button>
      </div>
      <div class="muted" id="test-${p.id}"></div>
    </div>`;
  }).join("");
}
$("#btnProviders").onclick = () => { $("#providerModal").classList.remove("hidden"); loadProviders(); };
$("#btnBannerConnect").onclick = () => { $("#providerModal").classList.remove("hidden"); loadProviders(); };
$("#btnProviderClose").onclick = () => $("#providerModal").classList.add("hidden");
$("#provList").addEventListener("click", async (e) => {
  const save = e.target.closest("[data-save]");
  const use = e.target.closest("[data-use]");
  const test = e.target.closest("[data-test]");
  try {
    if (save) {
      const id = save.dataset.save;
      const keyEl = document.querySelector(`[data-pkey="${id}"]`);
      const modelEl = document.querySelector(`[data-model="${id}"]`);
      const urlEl = document.querySelector(`[data-url="${id}"]`);
      const body = { id, model: modelEl ? modelEl.value : undefined };
      if (keyEl && keyEl.value.trim()) body.api_key = keyEl.value.trim();
      if (urlEl) body.base_url = urlEl.value.trim();
      await post("/api/providers/update", body);
      if (keyEl) keyEl.value = "";
      toast("Gespeichert");
      loadProviders();
    }
    if (use) {
      await post("/api/providers/active", { id: use.dataset.use });
      toast("Anbieter aktiv");
      loadProviders();
    }
    if (test) {
      const id = test.dataset.test;
      const out = $("#test-" + id);
      out.textContent = "Teste …";
      const r = await post("/api/providers/test", { id });
      out.textContent = (r.ok ? "OK · " : "Nicht bereit · ") + (r.detail || "");
    }
  } catch (err) { toast(err.message, true); }
});

refreshStatus().catch((e) => toast(e.message, true));
refreshScreen().catch(() => {});
loadProviders().catch(() => {});
loadProjects().catch(() => {});
