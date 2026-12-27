/* Flipper Zero Studio – Web-UI */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

async function api(path, opts = {}) {
  const res = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await res.json().catch(() => ({ ok: false, error: "Ungültige Antwort" }));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}
const post = (path, body = {}) => api(path, { method: "POST", body: JSON.stringify(body) });

let toastTimer;
function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (err ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.className = "toast"), 3200);
}
const pretty = (o) => (typeof o === "string" ? o : JSON.stringify(o, null, 2));
function escapeHtml(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

/* ---------- OLED ---------- */
function drawOled(canvas, pixels) {
  const ctx = canvas.getContext("2d");
  const scale = 8;
  canvas.width = 128 * scale;
  canvas.height = 64 * scale;
  ctx.fillStyle = "#140b03";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  if (!pixels) return;
  for (let y = 0; y < 64; y++) {
    for (let x = 0; x < 128; x++) {
      const on = pixels[y] && pixels[y][x];
      ctx.fillStyle = on ? "#ff9d2e" : "#1d1206";
      const pad = on ? 0.6 : 1.6;
      ctx.fillRect(x * scale + pad, y * scale + pad, scale - pad * 2, scale - pad * 2);
    }
  }
}

function applyScreen(st) {
  drawOled($("#oled"), st.pixels);
  drawOled($("#oledPreview"), st.pixels);
  const label = st.running_app ? "App: " + st.running_app : st.screen;
  $("#screenName").textContent = label;
  $("#previewState").textContent = label;
}

async function refreshScreen() {
  try { applyScreen(await api("/api/screen")); } catch (e) {}
}

async function press(key) {
  try {
    applyScreen(await post("/api/input", { key }));
    $("#led").classList.add("on");
    setTimeout(() => $("#led").classList.remove("on"), 120);
    refreshLog();
  } catch (e) { toast(e.message, true); }
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-key]");
  if (b) press(b.dataset.key);
});

document.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (["input", "textarea", "select"].includes(tag)) return;
  const map = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Enter: "ok", Escape: "back", Backspace: "back" };
  if (map[e.key]) { e.preventDefault(); press(map[e.key]); }
});

/* ---------- Tabs ---------- */
$("#tabs").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  $$("#tabs button").forEach((x) => x.classList.toggle("active", x === b));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + b.dataset.tab));
  if (b.dataset.tab === "mcp") loadMcp();
  if (b.dataset.tab === "modules") { loadIr(); loadSd("/ext"); loadGpio(); }
});

$("#modNav").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  $$("#modNav button").forEach((x) => x.classList.toggle("active", x === b));
  $$(".mod").forEach((m) => m.classList.toggle("active", m.id === "mod-" + b.dataset.mod));
});

/* ---------- Status / modes ---------- */
async function refreshStatus() {
  try {
    const st = await api("/api/status");
    $$("#modes button").forEach((b) => {
      const m = b.dataset.mode;
      b.classList.toggle("active", st.active_mode === m);
      if (m === "usb") b.classList.toggle("unavailable", !(st.ports.usb || []).some((p) => p.is_flipper));
      if (m === "bluetooth") b.classList.toggle("unavailable", !(st.ports.bluetooth || []).some((p) => p.exists));
    });
    $("#deviceMode").textContent = st.mode_label;
    const d = st.device || {};
    const usb = (st.ports.usb || []).map((p) => p.port + (p.is_flipper ? " (Flipper)" : "")).join(", ") || "keine";
    const bt = (st.ports.bluetooth || []).map((p) => p.port).join(", ") || "keine";
    const rows = [
      ["Aktiver Modus", st.mode_label + (st.sandbox_active ? " (simuliert)" : " (echte Hardware)")],
      ["Angefordert", st.requested_mode],
      ["Gerät", d.model || "–"],
      ["Firmware", [d.firmware, d.version].filter(Boolean).join(" ") || "–"],
      ["USB-Ports", usb],
      ["BT-Ports", bt],
      ["ufbt", st.ufbt_installed ? "installiert" : "nicht installiert"],
    ];
    if (st.last_error) rows.push(["Letzter Fehler", st.last_error]);
    $("#statusKv").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${escapeHtml(v)}</dd>`).join("");
  } catch (e) { toast(e.message, true); }
}
$("#refreshStatus").onclick = refreshStatus;

$("#modes").addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  try {
    const st = await post("/api/connect", { mode: b.dataset.mode });
    toast("Modus: " + st.mode_label);
  } catch (err) { toast(err.message, true); }
  refreshStatus();
});

/* ---------- CLI ---------- */
async function runCli() {
  const cmd = $("#cliInput").value.trim();
  if (!cmd) return;
  try {
    const r = await post("/api/cli", { command: cmd });
    $("#cliOut").textContent = ">: " + cmd + "\n" + (r.output || "") + "\n[" + r.mode_label + "]";
  } catch (e) { $("#cliOut").textContent = e.message; }
  refreshScreen(); refreshLog();
}
$("#cliRun").onclick = runCli;
$("#cliInput").addEventListener("keydown", (e) => { if (e.key === "Enter") runCli(); });

/* ---------- Log ---------- */
async function refreshLog() {
  try {
    const r = await api("/api/log?limit=80");
    const evs = r.events.slice().reverse();
    $("#logCount").textContent = evs.length + " Einträge";
    $("#eventLog").innerHTML = evs.length ? evs.map((e) => `<div class="ev"><span class="t">${e.t}</span><span class="k">${escapeHtml(e.kind)}</span><span>${escapeHtml(e.message)}</span></div>`).join("") : '<div class="muted">Noch keine Ereignisse.</div>';
  } catch (e) {}
}

/* ---------- FAP Studio ---------- */
let tpl = "gui";
let files = {};
let currentFile = "main.c";
let appid = null;

$("#tplGrid").addEventListener("click", (e) => {
  const b = e.target.closest(".tpl");
  if (!b) return;
  tpl = b.dataset.tpl;
  $$(".tpl").forEach((x) => x.classList.toggle("active", x === b));
});

function updateGutter() {
  const n = $("#editor").value.split("\n").length;
  $("#gutter").textContent = Array.from({ length: n }, (_, i) => i + 1).join("\n");
}
function showFile(name) {
  currentFile = name;
  $$(".ftab[data-file]").forEach((x) => x.classList.toggle("active", x.dataset.file === name));
  $("#editor").value = files[name] || "";
  updateGutter();
}
function stashFile() { if (Object.keys(files).length) files[currentFile] = $("#editor").value; }
$$(".ftab[data-file]").forEach((b) => b.addEventListener("click", () => { stashFile(); showFile(b.dataset.file); }));

$("#editor").addEventListener("input", updateGutter);
$("#editor").addEventListener("scroll", () => { $("#gutter").scrollTop = $("#editor").scrollTop; });
$("#editor").addEventListener("keydown", (e) => {
  if (e.key === "Tab") {
    e.preventDefault();
    const el = e.target, s = el.selectionStart;
    el.value = el.value.slice(0, s) + "    " + el.value.slice(el.selectionEnd);
    el.selectionStart = el.selectionEnd = s + 4;
    updateGutter();
  }
});

$("#btnScaffold").onclick = async () => {
  const name = $("#appName").value.trim() || "Vibe App";
  try {
    const r = await post("/api/fap/scaffold", { name, template: tpl, prompt: name });
    files = r.files; appid = r.appid;
    showFile("main.c");
    $("#editorMeta").textContent = r.appid + " · " + r.template_label;
    toast("Projekt erzeugt: " + r.appid);
  } catch (e) { toast(e.message, true); }
};

$("#btnRunVm").onclick = async () => {
  stashFile();
  if (!files["main.c"]) return toast("Erst Code generieren.", true);
  try {
    const r = await post("/api/fap/run", { appid: appid || "vibe_app", source: files["main.c"] });
    applyScreen(r.screen);
    const rt = r.screen.runtime || {};
    $("#runtimeNote").textContent = `VM-Runtime: ${rt.draw_calls ?? 0} Zeichenaufrufe · Draw: ${rt.draw_function || "–"} · Input: ${rt.input_function || "–"}. Vorschau der Canvas-Befehle, keine vollständige C-Kompilierung.`;
    $("#buildOut").textContent = pretty({ ok: r.ok, app: r.app, runtime: r.runtime });
    refreshLog();
  } catch (e) { toast(e.message, true); }
};

$("#btnBuild").onclick = async () => {
  stashFile();
  if (!appid) return toast("Erst Code generieren.", true);
  $("#buildOut").textContent = "Baue …";
  try {
    const r = await post("/api/fap/build", { appid, source: files["main.c"] });
    $("#buildOut").textContent = pretty({ ok: r.ok, build: r.build, validation: r.validation, fap: r.fap, output: r.output });
  } catch (e) { $("#buildOut").textContent = e.message; }
};

$("#btnDeploy").onclick = async () => {
  stashFile();
  if (!appid) return toast("Erst Code generieren.", true);
  try {
    const r = await post("/api/fap/deploy", { appid, source: files["main.c"] });
    $("#buildOut").textContent = pretty({ ok: r.ok, mode: r.mode_label, deployed: r.deployed, kind: r.deployed_kind, loader: r.loader_output });
    if (r.screen) applyScreen(r.screen);
    refreshLog();
  } catch (e) { $("#buildOut").textContent = e.message; }
};

/* ---------- IR ---------- */
const IR_LABELS = { Power: "Power", Vol_up: "Vol +", Vol_dn: "Vol −", Mute: "Mute", Source: "Source", Ch_next: "CH +", Ch_prev: "CH −", Menu: "Menü", Ok: "OK", Up: "▲", Down: "▼", Left: "◀", Right: "▶", Exit: "Exit", Info: "Info" };
async function loadIr() {
  try {
    let r;
    try { r = await api("/api/ir/signals?file=/ext/infrared/Blaupunkt_TV.ir"); }
    catch (e) { await post("/api/ir/preset", { preset: "blaupunkt_tv" }); r = await api("/api/ir/signals?file=/ext/infrared/Blaupunkt_TV.ir"); }
    const order = ["Power", "Mute", "Source", "Info", "Vol_up", "Vol_dn", "Ch_next", "Ch_prev"];
    const sigs = r.signals.slice().sort((a, b) => {
      const ia = order.indexOf(a.name), ib = order.indexOf(b.name);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    $("#remote").innerHTML = sigs.map((s) => `<button data-sig="${escapeHtml(s.name)}" class="${s.name === "Power" ? "power" : ""}">${escapeHtml(IR_LABELS[s.name] || s.name)}<small>${escapeHtml(s.protocol || "raw")}</small></button>`).join("");
  } catch (e) { toast(e.message, true); }
}
$("#remote").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-sig]");
  if (!b) return;
  try {
    $("#irOut").textContent = pretty(await post("/api/ir/send", { file: "/ext/infrared/Blaupunkt_TV.ir", signal: b.dataset.sig }));
    refreshLog(); refreshScreen();
  } catch (err) { $("#irOut").textContent = err.message; }
});
$("#btnIrManual").onclick = async () => {
  try { $("#irOut").textContent = pretty(await post("/api/ir/send", { protocol: $("#irProto").value, address: $("#irAddr").value, command: $("#irCmd").value })); refreshLog(); }
  catch (e) { $("#irOut").textContent = e.message; }
};
$("#btnIrRx").onclick = async () => {
  $("#irOut").textContent = "Empfange …";
  try { $("#irOut").textContent = pretty(await post("/api/ir/receive", { seconds: 4 })); refreshLog(); } catch (e) { $("#irOut").textContent = e.message; }
};
$("#btnIrPreset").onclick = async () => {
  try { const r = await post("/api/ir/preset", { preset: "blaupunkt_tv" }); $("#irOut").textContent = pretty(r); toast("Installiert: " + r.path + " [" + r.mode_label + "]"); loadIr(); }
  catch (e) { toast(e.message, true); }
};

/* ---------- NFC / RFID / SubGHz / BadUSB ---------- */
$("#btnNfcRead").onclick = async () => { try { $("#nfcOut").textContent = pretty(await post("/api/nfc/read", {})); refreshLog(); } catch (e) { $("#nfcOut").textContent = e.message; } };
$("#btnNfcSave").onclick = async () => { try { const r = await post("/api/nfc/read", { save_as: "scan_" + Date.now() }); $("#nfcOut").textContent = pretty(r); if (r.saved) $("#nfcFile").value = r.saved; } catch (e) { $("#nfcOut").textContent = e.message; } };
$("#btnNfcEmu").onclick = async () => { try { $("#nfcOut").textContent = pretty(await post("/api/nfc/emulate", { file: $("#nfcFile").value, seconds: 3 })); refreshScreen(); } catch (e) { $("#nfcOut").textContent = e.message; } };
$("#btnRfid").onclick = async () => { try { $("#rfidOut").textContent = pretty(await post("/api/rfid/read", {})); } catch (e) { $("#rfidOut").textContent = e.message; } };
$("#btnSubScan").onclick = async () => { $("#subOut").textContent = "Empfange …"; try { $("#subOut").textContent = pretty(await post("/api/subghz/scan", { frequency: +$("#subFreq").value, seconds: 4 })); } catch (e) { $("#subOut").textContent = e.message; } };
$("#btnSubTx").onclick = async () => { try { $("#subOut").textContent = pretty(await post("/api/subghz/tx", { key: $("#subKey").value, frequency: +$("#subFreq").value, confirm_legal: $("#subLegal").checked })); } catch (e) { $("#subOut").textContent = e.message; } };
$("#btnBad").onclick = async () => { try { const r = await post("/api/badusb/deploy", { filename: $("#badName").value, script: $("#badScript").value }); toast("Gespeichert: " + r.path); } catch (e) { toast(e.message, true); } };

/* ---------- ESP32 / GPIO ---------- */
async function espPlan(fetchRelease) {
  try { $("#espOut").textContent = pretty(await post("/api/esp32/plan", { firmware: $("#espFw").value, port: $("#espPort").value, fetch_release: fetchRelease })); }
  catch (e) { $("#espOut").textContent = e.message; }
}
$("#btnEspPlan").onclick = () => espPlan(false);
$("#btnEspRelease").onclick = () => espPlan(true);
async function uartSend() {
  const text = $("#uartInput").value;
  $("#uartInput").value = "";
  try { const r = await post("/api/esp32/uart", { text }); $("#uartOut").textContent = (r.console || [r.note]).join("\n"); }
  catch (e) { $("#uartOut").textContent = e.message; }
}
$("#btnUart").onclick = uartSend;
$("#uartInput").addEventListener("keydown", (e) => { if (e.key === "Enter") uartSend(); });

async function loadGpio() {
  try {
    const r = await api("/api/gpio");
    $("#gpioGrid").innerHTML = Object.entries(r.gpio).map(([pin, s]) => `<div class="gpio-pin"><span class="state ${s.value ? "high" : ""}"></span>${pin} · ${s.mode ? "Ausgang" : "Eingang"} · ${s.value ? "HIGH" : "LOW"}<div class="row"><button data-gpio="mode" data-pin="${pin}" data-val="${s.mode ? 0 : 1}">${s.mode ? "→ Eingang" : "→ Ausgang"}</button><button data-gpio="set" data-pin="${pin}" data-val="${s.value ? 0 : 1}">${s.value ? "LOW" : "HIGH"}</button></div></div>`).join("");
  } catch (e) {}
}
$("#gpioGrid").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-gpio]");
  if (!b) return;
  try { await post("/api/gpio", { action: b.dataset.gpio, pin: b.dataset.pin, value: +b.dataset.val }); loadGpio(); refreshScreen(); }
  catch (err) { toast(err.message, true); }
});

/* ---------- SD ---------- */
let sdPath = "/ext";
let sdFile = null;
async function loadSd(path) {
  try {
    const r = await api("/api/storage?path=" + encodeURIComponent(path));
    sdPath = path;
    $("#sdPath").textContent = path + "  [" + r.mode_label + "]";
    $("#sdList").innerHTML = r.entries.map((e) => `<div class="fi" data-name="${escapeHtml(e.name)}" data-type="${e.type}"><span>${e.type === "dir" ? "📁" : "📄"} ${escapeHtml(e.name)}</span><span class="sz">${e.type === "file" ? e.size + " B" : ""}</span></div>`).join("") || '<div class="fi muted">Leer</div>';
  } catch (e) { toast(e.message, true); }
}
$("#sdList").addEventListener("click", async (e) => {
  const fi = e.target.closest(".fi[data-name]");
  if (!fi) return;
  const full = sdPath.replace(/\/$/, "") + "/" + fi.dataset.name;
  if (fi.dataset.type === "dir") return loadSd(full);
  $$("#sdList .fi").forEach((x) => x.classList.toggle("sel", x === fi));
  try {
    const r = await api("/api/storage/read?path=" + encodeURIComponent(full));
    sdFile = full;
    $("#sdFileName").textContent = full;
    $("#sdContent").value = r.text !== undefined ? r.text : "[Binärdatei, Base64]\n" + r.base64;
  } catch (err) { toast(err.message, true); }
});
$("#sdUp").onclick = () => { if (sdPath !== "/ext") loadSd(sdPath.split("/").slice(0, -1).join("/") || "/ext"); };
$("#sdMkdir").onclick = async () => { const n = $("#sdNewName").value.trim(); if (!n) return; try { await post("/api/storage/mkdir", { path: sdPath + "/" + n }); loadSd(sdPath); } catch (e) { toast(e.message, true); } };
$("#sdNewFile").onclick = async () => { const n = $("#sdNewName").value.trim(); if (!n) return; try { await post("/api/storage/write", { path: sdPath + "/" + n, content: "" }); loadSd(sdPath); } catch (e) { toast(e.message, true); } };
$("#sdSave").onclick = async () => { if (!sdFile) return; try { await post("/api/storage/write", { path: sdFile, content: $("#sdContent").value }); toast("Gespeichert: " + sdFile); loadSd(sdPath); } catch (e) { toast(e.message, true); } };
$("#sdDelete").onclick = async () => { if (!sdFile) return; try { await post("/api/storage/delete", { path: sdFile, recursive: true }); toast("Gelöscht: " + sdFile); sdFile = null; $("#sdContent").value = ""; $("#sdFileName").textContent = "Keine Datei"; loadSd(sdPath); } catch (e) { toast(e.message, true); } };

/* ---------- Firmware ---------- */
$("#btnFw").onclick = async () => { $("#fwOut").textContent = "Frage GitHub ab …"; try { $("#fwOut").textContent = pretty(await post("/api/firmware/check", { channel: "all" })); } catch (e) { $("#fwOut").textContent = e.message; } };
$("#btnFwDl").onclick = async () => { $("#fwOut").textContent = "Lade …"; try { $("#fwOut").textContent = pretty(await post("/api/firmware/check", { channel: "official", download: true })); } catch (e) { $("#fwOut").textContent = e.message; } };

/* ---------- MCP ---------- */
let cfg = null;
let cfgKey = "grok_build";
let tools = [];
async function loadMcp() {
  try {
    cfg = await api("/api/mcp/config");
    showCfg(cfgKey);
    $("#cfgCmd").textContent = "Claude Code CLI: " + cfg.claude_code_command + " · HTTP: " + cfg.http_endpoint;
    const t = await api("/api/mcp/tools");
    tools = t.tools;
    $("#toolCount").textContent = t.count + " Tools";
    $("#toolSelect").innerHTML = tools.map((x) => `<option value="${x.name}">${x.name}</option>`).join("");
    $("#toolSelect").selectedIndex = 0;
    showTool();
  } catch (e) { toast(e.message, true); }
}
function showCfg(k) { cfgKey = k; $("#cfgOut").textContent = cfg ? pretty(cfg[k]) : ""; }
$("#cfgTabs").addEventListener("click", (e) => { const b = e.target.closest("[data-cfg]"); if (!b) return; $$("#cfgTabs .ftab").forEach((x) => x.classList.toggle("active", x === b)); showCfg(b.dataset.cfg); });
$("#btnCopyCfg").onclick = async () => { try { await navigator.clipboard.writeText($("#cfgOut").textContent); toast("Kopiert"); } catch (e) { toast("Kopieren nicht möglich", true); } };
function showTool() {
  const t = tools.find((x) => x.name === $("#toolSelect").value);
  if (!t) return;
  $("#toolDesc").textContent = t.description;
  const props = t.inputSchema.properties || {};
  const req = t.inputSchema.required || [];
  const sample = {};
  req.forEach((k) => { sample[k] = props[k] && props[k].type === "integer" ? 0 : props[k] && props[k].type === "boolean" ? false : ""; });
  $("#toolArgs").value = JSON.stringify(sample, null, 2);
}
$("#toolSelect").addEventListener("change", showTool);
$("#btnToolRun").onclick = async () => {
  let args;
  try { args = JSON.parse($("#toolArgs").value || "{}"); } catch (e) { return toast("Argumente sind kein gültiges JSON", true); }
  $("#toolOut").textContent = "Läuft …";
  try { const r = await post("/api/mcp/call", { name: $("#toolSelect").value, arguments: args }); $("#toolOut").textContent = r.content.map((c) => c.text).join("\n"); refreshScreen(); refreshLog(); refreshStatus(); }
  catch (e) { $("#toolOut").textContent = e.message; }
};

/* ---------- Init ---------- */
refreshStatus();
refreshScreen();
refreshLog();
setInterval(refreshScreen, 1500);
setInterval(refreshLog, 2500);
