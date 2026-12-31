/* SONARIS Wissensdatenbank & Engine-Viewer */
(function () {
  "use strict";
  var loaded = false;
  var currentTopic = "";
  var docsCache = [];

  function $(s) { return document.querySelector(s); }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function md(text) {
    return window.renderMarkdown ? window.renderMarkdown(text) : "<pre>" + esc(text) + "</pre>";
  }

  function renderDocList(activeId) {
    var list = $("#kbDocList");
    if (!list) return;
    list.innerHTML = docsCache.map(function (d) {
      var cls = "kb-doc-item" + (d.id === activeId ? " active" : "");
      return '<button class="' + cls + '" data-doc="' + esc(d.id) + '">' +
        '<span class="kb-doc-title">' + esc(d.title) + '</span>' +
        '<span class="kb-doc-meta">' + d.chunks + ' Abschnitte</span>' +
      '</button>';
    }).join("");
    list.querySelectorAll("[data-doc]").forEach(function (btn) {
      btn.addEventListener("click", function () { openDoc(btn.dataset.doc); });
    });
  }

  async function initKnowledge() {
    if (loaded) return;
    loaded = true;
    try {
      var r = await fetch("/api/knowledge");
      var d = await r.json();
      if (!d.ok) return;
      docsCache = d.documents || [];
      var st = d.stats || {};
      var meta = $("#kbMeta");
      if (meta) {
        meta.textContent = "Firmware " + (st.firmware_ref || "1.5.1") + " · SDK API " +
          (st.sdk_api_ref || "88.6") + " · " + (st.doc_count || 0) + " Module · " +
          (st.chunk_count || 0) + " Abschnitte (BM25)";
      }
      var badge = $("#badgeKnowledge");
      if (badge) badge.textContent = (st.doc_count || 12) + " Module · " + (st.chunk_count || 66) + " Chunks";
      renderDocList(docsCache[0] ? docsCache[0].id : "");
      if (docsCache[0]) openDoc(docsCache[0].id);
    } catch (e) {
      var b = $("#kbBody");
      if (b) b.innerHTML = '<p class="muted">Wissensdatenbank konnte nicht geladen werden.</p>';
    }
  }

  async function openDoc(docId) {
    renderDocList(docId);
    var r = await fetch("/api/knowledge/doc?id=" + encodeURIComponent(docId));
    var d = await r.json();
    if (!d.ok) return;
    currentTopic = d.title || docId;
    $("#kbTitle").textContent = d.title || docId;
    $("#kbSources").textContent = (d.stand ? "Stand: " + d.stand + " · " : "") + (d.sources ? "Quellen: " + d.sources : d.file);
    $("#kbBody").innerHTML = '<div class="kb-md">' + md(d.content || "") + '</div>';
  }

  async function openSystemPrompt() {
    renderDocList("__prompt__");
    var r = await fetch("/api/knowledge/system-prompt");
    var d = await r.json();
    if (!d.ok) return;
    currentTopic = "SONARIS Engine Systemprompt";
    $("#kbTitle").textContent = "SONARIS ENGINE — Fullstack-Entwicklungs-Systemprompt";
    $("#kbSources").textContent = d.path + " · Aktiv im App-Studio Coding-Agenten eingebunden";
    $("#kbBody").innerHTML = '<div class="kb-md">' + md(d.content || "") + '</div>';
  }

  async function runSearch(query) {
    var q = (query || "").trim();
    if (!q) {
      if (docsCache[0]) openDoc(docsCache[0].id);
      return;
    }
    currentTopic = q;
    var r = await fetch("/api/knowledge?q=" + encodeURIComponent(q) + "&top_k=8");
    var d = await r.json();
    if (!d.ok) return;
    var hits = d.results || [];
    $("#kbTitle").textContent = "Suchergebnisse für „" + q + "“";
    $("#kbSources").textContent = hits.length + " relevante Abschnitte über lokales BM25-Retrieval gefunden";
    if (!hits.length) {
      $("#kbBody").innerHTML = '<p class="muted">Keine Treffer gefunden. Probiere z. B. <code>CC1101</code>, <code>application.fam</code>, <code>ST25R3916</code> oder <code>BNetzA</code>.</p>';
      return;
    }
    $("#kbBody").innerHTML = hits.map(function (h) {
      return '<article class="kb-hit">' +
        '<div class="kb-hit-head">' +
          '<div><strong>' + esc(h.doc_title) + '</strong> · <span>' + esc(h.heading) + '</span></div>' +
          '<div class="kb-hit-actions">' +
            '<span class="kb-score">BM25 ' + h.score + '</span>' +
            '<button class="kb-open-doc" data-open-doc="' + esc(h.doc_id) + '">Volltext</button>' +
          '</div>' +
        '</div>' +
        '<div class="kb-hit-meta">' + esc(h.file) + (h.stand ? ' · ' + esc(h.stand) : '') + '</div>' +
        '<div class="kb-md">' + md(h.excerpt) + '</div>' +
      '</article>';
    }).join("");
    $("#kbBody").querySelectorAll("[data-open-doc]").forEach(function (btn) {
      btn.addEventListener("click", function () { openDoc(btn.dataset.openDoc); });
    });
  }

  function switchView(name) {
    var btn = document.querySelector('#views button[data-view="' + name + '"]');
    if (btn) btn.click();
  }

  function boot() {
    var qEl = $("#kbQuery");
    var btnSearch = $("#btnKbSearch");
    if (btnSearch) btnSearch.addEventListener("click", function () { runSearch(qEl.value); });
    if (qEl) qEl.addEventListener("keydown", function (e) { if (e.key === "Enter") runSearch(qEl.value); });
    document.querySelectorAll("#kbChips button").forEach(function (b) {
      b.addEventListener("click", function () {
        if (qEl) qEl.value = b.dataset.q || "";
        runSearch(b.dataset.q || "");
      });
    });
    var btnPrompt = $("#btnKbPrompt");
    if (btnPrompt) btnPrompt.addEventListener("click", openSystemPrompt);

    var btnAsk = $("#btnKbAskChat");
    if (btnAsk) btnAsk.addEventListener("click", function () {
      switchView("chat");
      var inp = $("#chatInput");
      if (inp) { inp.value = "Erkläre aus der Wissensdatenbank: " + (currentTopic || "Flipper Hardware"); inp.focus(); }
    });
    var btnStudio = $("#btnKbUseStudio");
    if (btnStudio) btnStudio.addEventListener("click", function () {
      switchView("studio");
      var inp = $("#promptInput");
      if (inp) { inp.value = "Entwickle eine Flipper-Zero-App zum Thema: " + (currentTopic || "GPIO & Display"); inp.focus(); }
    });

    // Load stats immediately for dashboard badge & lazy-open view
    initKnowledge();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
