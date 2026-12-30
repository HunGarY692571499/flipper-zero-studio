/* SONARIS Console Dashboard – Markdown-Renderer, Tastatur- & Gamepad-Navigation */
(function () {
  "use strict";

  window.renderMarkdown = function (raw) {
    var text = String(raw == null ? "" : raw);
    var esc = function (s) {
      return s.replace(/[&<>"]/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
      });
    };
    var blocks = [];
    var fenceRe = new RegExp("\x60\x60\x60([a-zA-Z0-9_-]*)\n?([\s\S]*?)\x60\x60\x60", "g");
    var inlineCodeRe = new RegExp("\x60([^\x60\n]+)\x60", "g");
    text = text.replace(fenceRe, function (_, lang, code) {
      var idx = blocks.length;
      blocks.push('<pre class="md-pre"><code>' + esc(code.replace(/\n$/, "")) + "</code></pre>");
      return "\u0000BLK" + idx + "\u0000";
    });
    var lines = esc(text).split(/\r?\n/);
    var out = [];
    var inList = false;
    var inline = function (l) {
      return l
        .replace(inlineCodeRe, '<code class="md-code">$1</code>')
        .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
        .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
    };
    for (var i = 0; i < lines.length; i++) {
      var l = lines[i];
      var bm = l.match(/^\u0000BLK(\d+)\u0000$/);
      if (bm) {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push(blocks[Number(bm[1])]);
        continue;
      }
      var hm = l.match(/^(#{1,3})\s+(.+)$/);
      if (hm) {
        if (inList) { out.push("</ul>"); inList = false; }
        out.push('<div class="md-h md-h' + hm[1].length + '">' + inline(hm[2]) + "</div>");
        continue;
      }
      var lm = l.match(/^\s*[-*•]\s+(.+)$/);
      if (lm) {
        if (!inList) { out.push('<ul class="md-list">'); inList = true; }
        out.push("<li>" + inline(lm[1]) + "</li>");
        continue;
      }
      if (inList) { out.push("</ul>"); inList = false; }
      if (l.trim() === "") out.push('<div class="md-gap"></div>');
      else out.push("<p>" + inline(l) + "</p>");
    }
    if (inList) out.push("</ul>");
    return out.join("");
  };

  function ready(fn) {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn);
    else fn();
  }

  ready(function () {
    var viewsEl = document.getElementById("views");
    var dashGrid = document.getElementById("dashGrid");
    if (!viewsEl || !dashGrid) return;

    var tabButtons = function () { return Array.from(viewsEl.querySelectorAll("button[data-view]")); };
    var tiles = function () { return Array.from(dashGrid.querySelectorAll(".dash-tile")); };
    var focusIdx = 0;

    function openView(name) {
      var btn = viewsEl.querySelector('button[data-view="' + name + '"]');
      if (btn) btn.click();
    }
    var wm = document.querySelector(".wordmark");
    if (wm) wm.addEventListener("click", function () { openView("home"); });

    function activeView() {
      var b = viewsEl.querySelector("button.active");
      return b ? b.dataset.view : "home";
    }

    function stepTab(delta) {
      var list = tabButtons();
      var idx = list.findIndex(function (b) { return b.classList.contains("active"); });
      var next = (idx + delta + list.length) % list.length;
      if (list[next]) list[next].click();
    }

    function setTileFocus(idx, scroll) {
      var list = tiles();
      if (!list.length) return;
      focusIdx = ((idx % list.length) + list.length) % list.length;
      list.forEach(function (t, i) { t.classList.toggle("focused", i === focusIdx); });
      if (scroll) {
        try { list[focusIdx].scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" }); } catch (_) {}
      }
    }

    function gridCols() {
      var list = tiles();
      if (list.length < 2) return 1;
      var y0 = list[0].getBoundingClientRect().top;
      var c = 1;
      for (var i = 1; i < list.length; i++) {
        if (Math.abs(list[i].getBoundingClientRect().top - y0) < 12) c++;
        else break;
      }
      return Math.max(1, c);
    }

    dashGrid.addEventListener("click", function (e) {
      var t = e.target.closest(".dash-tile");
      if (!t) return;
      var idx = tiles().indexOf(t);
      if (idx >= 0) setTileFocus(idx, false);
      if (t.dataset.open) openView(t.dataset.open);
    });

    dashGrid.addEventListener("pointerenter", function (e) {
      var t = e.target.closest(".dash-tile");
      if (!t) return;
      var idx = tiles().indexOf(t);
      if (idx >= 0) setTileFocus(idx, false);
    }, true);

    var heroActions = document.getElementById("heroActions");
    if (heroActions) {
      heroActions.addEventListener("click", function (e) {
        var b = e.target.closest("[data-open]");
        if (b) openView(b.dataset.open);
      });
    }

    setTileFocus(0, false);

    function isTyping() {
      var el = document.activeElement;
      if (!el) return false;
      var tag = el.tagName;
      return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
    }

    document.addEventListener("keydown", function (e) {
      if (isTyping()) return;
      var modal = document.getElementById("connectModal");
      if (modal && !modal.classList.contains("hidden")) return;
      var view = activeView();
      if (e.key === "[" || (e.key === "q" && !e.ctrlKey && !e.metaKey && !e.altKey)) {
        e.preventDefault(); stepTab(-1); return;
      }
      if (e.key === "]" || (e.key === "e" && !e.ctrlKey && !e.metaKey && !e.altKey)) {
        e.preventDefault(); stepTab(1); return;
      }
      if (e.key === "Escape" && view !== "home") {
        e.preventDefault(); openView("home"); return;
      }
      if (view !== "home") return;
      var cols = gridCols();
      if (e.key === "ArrowRight") { e.preventDefault(); setTileFocus(focusIdx + 1, true); }
      else if (e.key === "ArrowLeft") { e.preventDefault(); setTileFocus(focusIdx - 1, true); }
      else if (e.key === "ArrowDown") { e.preventDefault(); setTileFocus(focusIdx + cols, true); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setTileFocus(focusIdx - cols, true); }
      else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        var t = tiles()[focusIdx];
        if (t && t.dataset.open) openView(t.dataset.open);
      }
    });

    var gpBadge = document.getElementById("gamepadBadge");
    var lastMove = 0;
    var prevBtns = {};

    function pollGamepad() {
      var pads = navigator.getGamepads ? Array.from(navigator.getGamepads()).filter(Boolean) : [];
      if (gpBadge) {
        gpBadge.classList.toggle("on", pads.length > 0);
        gpBadge.textContent = pads.length ? "GAMEPAD AKTIV" : "TASTATUR / GAMEPAD";
      }
      var gp = pads[0];
      if (gp) {
        var now = performance.now();
        var pressed = function (i) { return !!(gp.buttons[i] && gp.buttons[i].pressed); };
        var edge = function (i) {
          var cur = pressed(i);
          var hit = cur && !prevBtns[i];
          prevBtns[i] = cur;
          return hit;
        };
        if (edge(4)) stepTab(-1);
        if (edge(5)) stepTab(1);
        if (edge(1) && activeView() !== "home") openView("home");
        if (edge(0) && activeView() === "home") {
          var t = tiles()[focusIdx];
          if (t && t.dataset.open) openView(t.dataset.open);
        }
        if (activeView() === "home" && now - lastMove > 180) {
          var ax = gp.axes[0] || 0, ay = gp.axes[1] || 0;
          var cols = gridCols();
          if (pressed(15) || ax > 0.55) { setTileFocus(focusIdx + 1, true); lastMove = now; }
          else if (pressed(14) || ax < -0.55) { setTileFocus(focusIdx - 1, true); lastMove = now; }
          else if (pressed(13) || ay > 0.55) { setTileFocus(focusIdx + cols, true); lastMove = now; }
          else if (pressed(12) || ay < -0.55) { setTileFocus(focusIdx - cols, true); lastMove = now; }
        }
      }
      requestAnimationFrame(pollGamepad);
    }
    if (typeof navigator !== "undefined" && navigator.getGamepads) {
      requestAnimationFrame(pollGamepad);
    }

    async function refreshHome() {
      try {
        var [st, pr, pj, ml, gl] = await Promise.all([
          fetch("/api/status").then(function (r) { return r.json(); }).catch(function () { return {}; }),
          fetch("/api/providers").then(function (r) { return r.json(); }).catch(function () { return {}; }),
          fetch("/api/vibecode/projects").then(function (r) { return r.json(); }).catch(function () { return {}; }),
          fetch("/api/music/library").then(function (r) { return r.json(); }).catch(function () { return {}; }),
          fetch("/api/media/library").then(function (r) { return r.json(); }).catch(function () { return {}; }),
        ]);
        var devEl = document.getElementById("homeDevVal");
        if (devEl) devEl.textContent = st.hardware_connected ? ((st.device && st.device.name) || "USB Flipper") : (st.hosted ? "VM-Sandbox (Online)" : "VM-Sandbox");
        var aiEl = document.getElementById("homeAiVal");
        var active = pr.active || "";
        var found = (pr.providers || []).find(function (x) { return x.id === active; });
        if (aiEl) aiEl.textContent = found ? found.label : "Kein Anbieter (Lokal-Fallback)";
        var bStudio = document.getElementById("badgeStudio");
        if (bStudio) bStudio.textContent = ((pj.projects || []).length) + " Projekte";
        var bMedia = document.getElementById("badgeMedia");
        if (bMedia) bMedia.textContent = ((gl.items || []).length) + " auf SD · Pixel-Editor";
        var bMusic = document.getElementById("badgeMusic");
        if (bMusic) bMusic.textContent = ((ml.items || []).length) + " Tracks · Piezo";
        var bProv = document.getElementById("badgeProviders");
        if (bProv) bProv.textContent = found ? ("Aktiv: " + found.label) : "API-Keys verbinden";
        var bDev = document.getElementById("badgeDevice");
        if (bDev) bDev.textContent = st.hardware_connected ? "USB verbunden" : "VM-Sandbox bereit";
      } catch (_) {}
    }
    window.refreshSonarisHome = refreshHome;
    refreshHome();
    viewsEl.addEventListener("click", function (e) {
      var b = e.target.closest("button[data-view]");
      if (b && b.dataset.view === "home") refreshHome();
    });
  });
})();
