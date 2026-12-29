/* SONARIS – Browser-Sitzung, relative Pfade, Hosted-Modus (HF Space), Intro */
(function () {
  "use strict";
  var mem = {};
  function get(k) { try { var v = localStorage.getItem(k); return v === null ? (mem[k] || null) : v; } catch (e) { return mem[k] || null; } }
  function set(k, v) { mem[k] = v; try { localStorage.setItem(k, v); } catch (e) {} }
  var sid = get("fzs.session");
  if (!sid || !/^[A-Za-z0-9_-]{8,64}$/.test(sid)) {
    sid = "";
    try { sid = crypto.randomUUID().replace(/-/g, ""); } catch (e) {}
    if (!sid) sid = (Date.now().toString(36) + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2)).slice(0, 24);
    set("fzs.session", sid);
  }
  window.fzsSessionId = sid;
  function prov() {
    try { var p = JSON.parse(get("fzs.providers") || "null"); if (p && typeof p === "object") { p.providers = p.providers || {}; return p; } } catch (e) {}
    return { active: "", providers: {} };
  }
  function b64(s) { return btoa(unescape(encodeURIComponent(s))); }
  var base = new URL(".", location.href);
  function rel(url) {
    if (typeof url !== "string") return url;
    if (url.charAt(0) === "/" && url.charAt(1) !== "/") return new URL(url.slice(1), base).toString();
    return url;
  }
  window.fzsUrl = function (url) {
    var u = rel(url);
    if (!window.fzsHosted) return u;
    return u + (u.indexOf("?") >= 0 ? "&" : "?") + "fzs_session=" + encodeURIComponent(sid);
  };
  var nativeFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || "";
    var isReq = typeof Request !== "undefined" && input instanceof Request;
    init = Object.assign({}, init || {});
    var headers = new Headers(init.headers || (isReq ? input.headers : undefined) || {});
    var sameOrigin = true;
    try { sameOrigin = new URL(rel(url), location.href).origin === location.origin; } catch (e) {}
    if (sameOrigin) {
      headers.set("X-FZS-Session", sid);
      var p = prov();
      if (p.active || Object.keys(p.providers).length) headers.set("X-FZS-Providers", b64(JSON.stringify(p)));
    }
    init.headers = headers;
    var target = typeof input === "string" ? rel(input) : input;
    var bodyText = typeof init.body === "string" ? init.body : null;
    return nativeFetch(target, init).then(function (res) {
      var path = "";
      try { path = new URL(rel(url), location.href).pathname; } catch (e) {}
      if (res.ok && /\/api\/providers(\/(update|active))?$/.test(path)) {
        return res.clone().json().then(function (data) {
          if (data && data.storage === "browser" && bodyText && /\/(update|active)$/.test(path)) {
            var body = {};
            try { body = JSON.parse(bodyText); } catch (e) {}
            var st = prov();
            if (/\/active$/.test(path)) {
              st.active = body.id || data.active || "";
            } else if (body.id) {
              var entry = st.providers[body.id] || {};
              if (body.clear_key) delete entry.api_key;
              else if (body.api_key && String(body.api_key).indexOf("...") < 0) entry.api_key = String(body.api_key).trim();
              if (body.model && String(body.model).trim()) entry.model = String(body.model).trim();
              if (body.base_url !== undefined && body.base_url !== null) entry.base_url = String(body.base_url).trim();
              if (body.label !== undefined && body.label !== null && body.id === "custom") entry.label = String(body.label).trim();
              st.providers[body.id] = entry;
            }
            set("fzs.providers", JSON.stringify(st));
          }
          return res;
        }).catch(function () { return res; });
      }
      return res;
    });
  };

  function ready(fn) { if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fn); else fn(); }
  ready(function () {
    // Intro
    var intro = document.getElementById("sonarisIntro");
    if (intro) {
      var hide = function () { intro.classList.add("done"); setTimeout(function () { intro.remove(); }, 600); };
      setTimeout(hide, 1500);
      intro.addEventListener("click", hide);
    }
    // Hosted-Hinweis
    nativeFetch(rel("/api/status"), { headers: { "X-FZS-Session": sid } }).then(function (r) { return r.json(); }).then(function (st) {
      window.fzsHosted = !!st.hosted;
      if (st.hosted) {
        document.body.classList.add("hosted");
        var note = document.getElementById("hostedNote");
        if (note) note.classList.remove("hidden");
        document.querySelectorAll("#btnExport, #btnExportCode").forEach(function (a) {
          new MutationObserver(function () {
            var h = a.getAttribute("href") || "";
            if (h.indexOf("/api/") >= 0 && h.indexOf("fzs_session=") < 0) a.setAttribute("href", window.fzsUrl(h));
          }).observe(a, { attributes: true, attributeFilter: ["href"] });
        });
        var frame = document.getElementById("companionFrame");
        if (frame) new MutationObserver(function () {
          var h = frame.getAttribute("src") || "";
          if (h.indexOf("/api/") >= 0 && h.indexOf("fzs_session=") < 0) frame.setAttribute("src", window.fzsUrl(h));
        }).observe(frame, { attributes: true, attributeFilter: ["src"] });
      }
    }).catch(function () {});
  });
})();
