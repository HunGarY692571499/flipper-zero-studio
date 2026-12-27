/* Lovable-style Coding Studio */
let studioApp = "";

function mountStudio() {
  const fap = document.getElementById("tab-fap");
  const sandbox = document.getElementById("tab-sandbox");
  const modules = document.getElementById("tab-modules");
  const mcp = document.getElementById("tab-mcp");
  const providers = document.getElementById("tab-providers");
  if (fap) document.getElementById("codeMount").appendChild(fap);
  if (sandbox) document.getElementById("hardwareMount").appendChild(sandbox);
  if (modules) document.getElementById("hardwareMount").appendChild(modules);
  if (mcp) document.getElementById("mcpMount").appendChild(mcp);
  if (providers) document.getElementById("drawerMount").appendChild(providers);
  [fap, sandbox, modules, mcp, providers].forEach((el) => { if (el) el.classList.add("active"); });
}

function setWork(name) {
  document.querySelectorAll("#workModes button").forEach((b) => b.classList.toggle("active", b.dataset.work === name));
  document.querySelectorAll(".work-view").forEach((v) => v.classList.toggle("active", v.id === "work-" + name));
  if (name === "hardware") { if (typeof loadIr === "function") loadIr(); if (typeof loadSd === "function") loadSd("/ext"); }
  if (name === "mcp" && typeof loadMcp === "function") loadMcp();
}

function addTurn(html, cls) {
  const box = document.getElementById("agentTimeline");
  const div = document.createElement("div");
  div.className = "agent-card " + (cls || "");
  div.innerHTML = html;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
  return div;
}

function iconFor(ev) {
  if (ev.type === "plan") return "Plan";
  if (ev.type === "fix") return "Auto-Fix";
  if (ev.type === "check") return ev.ok ? "VM-Check bestanden" : "VM-Check";
  if (ev.type === "snapshot") return "Version " + ev.version;
  if (ev.name === "write_file" || ev.name === "patch_file") return ev.text || ev.path || "Datei";
  return ev.text || ev.type;
}

async function refreshStudioScreen() {
  const scr = await api("/api/screen");
  const canvas = document.getElementById("studioOled");
  if (canvas && scr.pixels) drawOled(canvas, scr.pixels);
}

async function refreshProjects() {
  const data = await api("/api/vibecode/projects");
  const sel = document.getElementById("projectSwitch");
  const current = studioApp;
  sel.innerHTML = '<option value="">Neues Projekt</option>' + (data.projects || []).map((p) => '<option value="' + escapeHtml(p) + '">' + escapeHtml(p) + '</option>').join("");
  sel.value = current;
}

async function refreshProviderPill() {
  const data = await api("/api/providers");
  const active = data.active;
  const item = (data.providers || []).find((p) => p.id === active);
  document.getElementById("providerPill").textContent = item ? "KI: " + item.label : "KI: Offline";
  document.getElementById("providerBanner").classList.toggle("hidden", !!active);
}

function showResult(result) {
  studioApp = result.appid || studioApp;
  const versions = (result.versions || []).map((v) => '<button class="ver" data-rollback="' + escapeHtml(v.version) + '">' + escapeHtml(v.version) + '</button>').join("");
  addTurn('<b>' + escapeHtml(result.summary || "Fertig") + '</b><div class="versions">' + versions + (versions ? ' <button data-rollback="prev">Rollback</button>' : '') + '</div>', "done");
  if (result.banner) document.getElementById("providerBanner").classList.remove("hidden");
  const pv = result.preview || {};
  const ufbt = pv.ufbt || {};
  document.getElementById("previewBadges").innerHTML =
    '<span class="pill ' + (pv.oled_active ? "ok" : "") + '">' + (pv.oled_active ? "OLED aktiv" : "OLED leer") + '</span>' +
    '<span class="pill ' + (pv.ok ? "ok" : "") + '">' + (pv.ok ? "C-Syntax OK" : "Prüfung offen") + '</span>' +
    '<span class="pill">' + (ufbt.installed ? "ufbt bereit" : "ufbt nicht installiert") + '</span>' +
    '<span class="pill">' + escapeHtml(result.version || "") + '</span>';
  const frame = document.getElementById("companionFrame");
  if (result.companion_preview) {
    frame.src = result.companion_preview + "?t=" + Date.now();
    document.getElementById("companionUrl").textContent = result.companion_preview;
    document.getElementById("companionWrap").classList.remove("hidden");
  } else {
    frame.removeAttribute("src");
    document.getElementById("companionWrap").classList.add("hidden");
  }
  document.getElementById("btnStudioExport").href = "/api/projects/" + encodeURIComponent(studioApp) + "/export.zip";
  if (studioApp) {
    api("/api/vibecode/project?appid=" + encodeURIComponent(studioApp)).then((proj) => {
      files = proj.files || {};
      appid = studioApp;
      currentFile = files["main.c"] ? "main.c" : Object.keys(files)[0];
      if (currentFile) showFile(currentFile);
      if (typeof renderTree === "function") renderTree(files);
      const meta = document.getElementById("editorMeta");
      if (meta) meta.textContent = studioApp;
    }).catch(() => {});
  }
  refreshStudioScreen();
  refreshProjects();
}

function sendAgent(prompt) {
  prompt = (prompt || "").trim();
  if (!prompt) return;
  addTurn("<b>Du</b><div>" + escapeHtml(prompt) + "</div>", "user");
  const params = new URLSearchParams({ prompt });
  if (studioApp) params.set("appid", studioApp);
  const es = new EventSource("/api/agent/stream?" + params.toString());
  es.onmessage = (msg) => {
    const ev = JSON.parse(msg.data);
    if (ev.type === "result") {
      showResult(ev);
      es.close();
      return;
    }
    if (ev.type === "done") return;
    if (ev.type === "start" && ev.banner) document.getElementById("providerBanner").classList.remove("hidden");
    if (ev.type === "start") return;
    addTurn("<span>" + escapeHtml(iconFor(ev)) + "</span>" + (ev.type === "plan" ? "<div>" + escapeHtml(ev.text || "") + "</div>" : ""), ev.type);
  };
  es.onerror = () => es.close();
}

mountStudio();

document.getElementById("workModes").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) setWork(b.dataset.work);
});
document.getElementById("starterChips").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (b) sendAgent(b.dataset.prompt);
});
document.getElementById("btnAgentSend").onclick = () => {
  const el = document.getElementById("agentPrompt");
  sendAgent(el.value);
  el.value = "";
};
document.getElementById("agentPrompt").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    document.getElementById("btnAgentSend").click();
  }
});
document.getElementById("providerPill").onclick = () => document.getElementById("providerDrawer").classList.remove("hidden");
document.getElementById("btnBannerConnect").onclick = () => document.getElementById("providerDrawer").classList.remove("hidden");
document.getElementById("btnDrawerClose").onclick = () => { document.getElementById("providerDrawer").classList.add("hidden"); refreshProviderPill(); };
document.getElementById("projectSwitch").onchange = async (e) => {
  studioApp = e.target.value;
  if (!studioApp) return;
  const proj = await api("/api/vibecode/project?appid=" + encodeURIComponent(studioApp));
  files = proj.files || {};
  appid = studioApp;
  if (files["main.c"]) {
    const r = await post("/api/fap/run", { appid: studioApp, source: files["main.c"] });
    if (r.screen) drawOled(document.getElementById("studioOled"), r.screen.pixels);
  }
  document.getElementById("btnStudioExport").href = "/api/projects/" + encodeURIComponent(studioApp) + "/export.zip";
};
document.getElementById("btnStudioBuild").onclick = async () => {
  if (!studioApp) return toast("Erst ein Projekt erzeugen.", true);
  const r = await post("/api/fap/build", { appid: studioApp });
  toast(r.ok ? "Build fertig" : "Build mit Hinweisen");
};
document.getElementById("btnStudioDeploy").onclick = async () => {
  if (!studioApp) return toast("Erst ein Projekt erzeugen.", true);
  const r = await post("/api/fap/deploy", { appid: studioApp });
  toast("Deploy: " + (r.mode_label || "ok"));
  refreshStudioScreen();
};
document.getElementById("agentTimeline").addEventListener("click", async (e) => {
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
  showResult({ ...r, summary: "Zurück auf " + version, versions, companion_preview: r.preview && r.preview.companion_preview });
});

refreshProviderPill();
refreshProjects();
refreshStudioScreen();
setInterval(refreshStudioScreen, 2000);

async function loadInitialProject() {
  const data = await api("/api/vibecode/projects");
  const projects = data.projects || [];
  const pick = projects.includes("heart_rate_bpm") ? "heart_rate_bpm" : projects[projects.length - 1];
  if (!pick) return;
  studioApp = pick;
  document.getElementById("projectSwitch").value = pick;
  const proj = await api("/api/vibecode/project?appid=" + encodeURIComponent(pick));
  files = proj.files || {};
  appid = pick;
  if (files["main.c"]) {
    const r = await post("/api/fap/run", { appid: pick, source: files["main.c"] });
    if (r.screen && r.screen.pixels) drawOled(document.getElementById("studioOled"), r.screen.pixels);
  }
  if (files["companion/index.html"] || files["companion/dashboard.html"]) {
    const url = "/api/projects/" + encodeURIComponent(pick) + "/preview/index.html";
    document.getElementById("companionFrame").src = url;
    document.getElementById("companionUrl").textContent = url;
    document.getElementById("companionWrap").classList.remove("hidden");
  }
  document.getElementById("btnStudioExport").href = "/api/projects/" + encodeURIComponent(pick) + "/export.zip";
  document.getElementById("previewBadges").innerHTML = '<span class="pill ok">OLED aktiv</span><span class="pill">' + pick + '</span>';
}
loadInitialProject().catch(() => {});
