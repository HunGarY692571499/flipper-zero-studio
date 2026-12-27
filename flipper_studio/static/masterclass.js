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
  if (name === "device") { refreshStatus(); loadIr(); loadSd("/ext"); }
  if (name === "code") { loadProjects(); loadMcp(); if (studioApp) openProject(studioApp); }
}

$("#views").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) setView(b.dataset.view);
});

function permissionProblem(text) {
  return /permission denied|zugriff verweigert|errno 13/i.test(String(text || ""));
}
function showPerm(show) {
  $("#permFix").classList.toggle("hidden", !show);
  $("#modalPerm").classList.toggle("hidden", !show);
}

function deviceName(st) {
  const d = st.device || {};
  return d.name || d.hardware_name || d.model || "Flipper";
}

async function refreshStatus() {
  const st = await api("/api/status");
  hardwareConnected = !!st.hardware_connected;
  const name = deviceName(st);
  $("#connDot").classList.toggle("on", hardwareConnected);
  $("#connLabel").textContent = hardwareConnected ? "Verbunden: " + name : "Gerät verbinden";
  $("#statusLed").classList.toggle("on", hardwareConnected);
  const summary = hardwareConnected ? "Verbunden: " + name : "Nicht verbunden";
  $("#deviceSummary").textContent = summary;
  $("#connectState").textContent = summary;
  const usb = (st.ports && st.ports.usb) || [];
  const bt = (st.ports && st.ports.bluetooth) || [];
  const rows = [
    ["Status", summary],
    ["USB-Ports", usb.map((p) => p.port + (p.is_flipper ? " (Flipper)" : "")).join(", ") || "keine"],
    ["Bluetooth", bt.map((p) => p.port).join(", ") || "keine"],
    ["Firmware", hardwareConnected ? ((st.device && (st.device.firmware || st.device.version)) || "–") : "–"],
  ];
  if (st.last_error) rows.push(["Hinweis", st.last_error]);
  $("#deviceInfo").innerHTML = rows.map(([k, v]) => `<dt>${escapeHtml(k)}</dt><dd>${escapeHtml(v)}</dd>`).join("");
  const ports = [];
  usb.forEach((p) => ports.push(`<div>${escapeHtml(p.port)}${p.is_flipper ? " · Flipper Zero" : ""}</div>`));
  bt.forEach((p) => ports.push(`<div>${escapeHtml(p.port)} · Bluetooth</div>`));
  $("#portList").innerHTML = ports.join("") || "<div class=muted>Kein Flipper an USB gefunden.</div>";
  showPerm(permissionProblem(st.last_error));
  return st;
}

async function connectMode(mode, port) {
  try {
    const body = { mode };
    if (port) body.port = port;
    const st = await post("/api/connect", body);
    if (st.hardware_connected) toast("Gerät verbunden");
    else if (mode !== "sandbox") toast("Kein Gerät verbunden", true);
    await refreshStatus();
    return st;
  } catch (e) {
    showPerm(permissionProblem(e.message));
    toast(e.message, true);
    await refreshStatus().catch(() => {});
  }
}

$("#btnConnect").onclick = async () => {
  $("#connectModal").classList.remove("hidden");
  await refreshStatus();
};
$("#btnConnectClose").onclick = () => $("#connectModal").classList.add("hidden");
$("#btnModalScan").onclick = () => refreshStatus();
$("#btnScanUsb").onclick = () => refreshStatus();
$("#btnConnectUsb").onclick = $("#btnModalUsb").onclick = () => connectMode("usb");
$("#btnConnectBt").onclick = $("#btnModalBt").onclick = () => connectMode("bluetooth", $("#btPort").value.trim() || undefined);
$("#btnDisconnect").onclick = () => connectMode("sandbox");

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

const IR_ORDER = ["Power", "Vol_up", "Vol_dn", "Mute", "Source", "Ch_next", "Ch_prev", "Menu", "Ok", "Up", "Down", "Left", "Right", "Exit", "Info"];
async function loadIr() {
  try {
    await post("/api/ir/preset", { preset: "blaupunkt_tv" });
    const sigs = (await api("/api/ir/signals")).signals || [];
    const names = sigs.map((s) => s.name || s);
    const ordered = IR_ORDER.filter((n) => names.includes(n)).concat(names.filter((n) => !IR_ORDER.includes(n)));
    $("#irRemote").innerHTML = ordered.map((n) => `<button data-ir="${escapeHtml(n)}">${escapeHtml(n)}</button>`).join("");
  } catch (e) {
    $("#irRemote").innerHTML = `<span class="muted">${escapeHtml(e.message)}</span>`;
  }
}
$("#irRemote").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-ir]");
  if (!b) return;
  $("#statusLed").classList.add("ir");
  setTimeout(() => $("#statusLed").classList.remove("ir"), 400);
  try {
    await post("/api/ir/send", { file: "/ext/infrared/Blaupunkt_TV.ir", signal: b.dataset.ir });
    toast("IR: " + b.dataset.ir);
  } catch (err) { toast(err.message, true); }
});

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
