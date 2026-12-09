// Injected by the Tauri shell into every document of the main window.
//
// 1. target="_blank" links: WebView2 denies new windows by default. Keep
//    same-origin Nuxt routes inside the SPA and let the Rust side open
//    external links in the system browser.
// 2. Desktop navigation toolbar: back / forward / refresh / restart.
(function () {
  if (window.__mybooksDesktopInit) return;
  window.__mybooksDesktopInit = true;

  var isTauri = !!(window.__TAURI_INTERNALS__ || window.__TAURI__);

  function sameOrigin(u) {
    try {
      return u.origin === window.location.origin;
    } catch (e) {
      return false;
    }
  }

  // 这些路径由后端直接服务（阅读器 HTML、封面/提取、API、OPDS、WebDAV），
  // 不是 Nuxt 页面。交给前端 router 会被 generic `/:meta/:name?` 页面接住
  // 并去请求 `/api/read/1` → 404。
  function backendPath(path) {
    if (!path) return false;
    if (path === "/read" || path.indexOf("/read/") === 0) return true;
    if (path === "/reader" || path.indexOf("/reader/") === 0) return true;
    if (path === "/readerx" || path.indexOf("/readerx/") === 0) return true;
    if (path.indexOf("/get/") === 0) return true;
    if (path.indexOf("/api/") === 0) return true;
    if (path.indexOf("/static/") === 0) return true;
    if (path.indexOf("/__mybooks_static__/") === 0) return true;
    if (path === "/opds" || path.indexOf("/opds/") === 0) return true;
    if (path === "/webdav" || path.indexOf("/webdav/") === 0) return true;
    return false;
  }

  function go(href) {
    var u;
    try {
      u = new URL(href, window.location.href);
    } catch (e) {
      window.location.href = href;
      return;
    }
    if (!sameOrigin(u)) {
      // 外链交给 WebView2 的 new-window 回调（Rust 侧用系统浏览器打开）。
      window.open(href, "_blank");
      return;
    }
    var target = u.pathname + u.search + u.hash;
    var nuxt = window.$nuxt;
    if (nuxt && nuxt.$router && !backendPath(u.pathname)) {
      nuxt.$router.push(target).catch(function () {
        window.location.href = href;
      });
    } else {
      // Full navigation; the Rust shell turns /read/* into a reader window.
      window.location.href = href;
    }
  }

  document.addEventListener(
    "click",
    function (e) {
      var node = e.target;
      while (node && node.nodeType === 1 && node.tagName !== "A") {
        node = node.parentNode;
      }
      if (!node || node.tagName !== "A") return;
      var href = node.getAttribute("href");
      if (!href || href.charAt(0) === "#") return;
      if (node.getAttribute("target") !== "_blank") return;
      var u;
      try {
        u = new URL(href, window.location.href);
      } catch (err) {
        return;
      }
      // 外链不要 preventDefault：让 WebView2 触发 new-window，Rust 用
      // 系统浏览器打开；在这里拦下会变成 WebView 内整页跳走。
      if (!sameOrigin(u)) return;
      e.preventDefault();
      e.stopPropagation();
      go(href);
    },
    true,
  );

  var _open = window.open;
  window.open = function (url) {
    if (!url) return null;
    var u;
    try {
      u = new URL(String(url), window.location.href);
    } catch (e) {
      return _open.apply(window, arguments);
    }
    if (sameOrigin(u)) {
      go(String(url));
      return null;
    }
    return _open.apply(window, arguments);
  };

  // ------------------------- desktop nav toolbar -------------------------

  var NAV_ID = "mybooks-desktop-nav";
  var ICONS = {
    back: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 18l-6-6 6-6"/></svg>',
    forward: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 18l6-6-6-6"/></svg>',
    refresh:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>',
    restart:
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v9"/><path d="M6.4 7.6a8 8 0 1 0 11.2 0"/></svg>',
  };

  function navButton(label, icon, handler) {
    var button = document.createElement("button");
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.innerHTML = icon;
    button.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      handler();
    });
    return button;
  }

  function restartBackend() {
    if (!isTauri) return;
    if (
      !window.confirm(
        "重启 MyBooks 服务？阅读窗口会关闭，后台任务会短暂中断。",
      )
    ) {
      return;
    }
    try {
      var api = window.__TAURI__ && window.__TAURI__.core;
      var invoke = api && api.invoke;
      if (!invoke) {
        var internals = window.__TAURI_INTERNALS__;
        invoke = internals && internals.invoke;
      }
      if (!invoke) return;
      var result = invoke("restart_backend");
      if (result && result.catch) {
        result.catch(function (err) {
          console.error("[MyBooks] restart failed", err);
        });
      }
    } catch (err) {
      console.error("[MyBooks] restart failed", err);
    }
  }

  function installNav() {
    if (location.protocol !== "http:" && location.protocol !== "https:") return;
    if (document.getElementById(NAV_ID)) return;
    var host = document.querySelector(".v-app-bar .v-toolbar__content");
    if (!host) return;

    var box = document.createElement("div");
    box.id = NAV_ID;
    box.style.cssText =
      "display:flex;align-items:center;gap:2px;margin-right:6px;flex:0 0 auto;";

    var style = document.createElement("style");
    style.textContent =
      "#" +
      NAV_ID +
      " button{width:32px;height:32px;padding:0;border:0;border-radius:8px;" +
      "background:transparent;color:inherit;display:inline-flex;align-items:center;" +
      "justify-content:center;cursor:pointer;opacity:.82;transition:background .15s,opacity .15s}" +
      "#" +
      NAV_ID +
      " button:hover{background:rgba(127,127,127,.22);opacity:1}" +
      "#" +
      NAV_ID +
      " button:active{transform:scale(.96)}" +
      "#" +
      NAV_ID +
      " svg{width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:2;" +
      "stroke-linecap:round;stroke-linejoin:round}";
    box.appendChild(style);
    box.appendChild(navButton("返回 (Alt+←)", ICONS.back, function () { history.back(); }));
    box.appendChild(navButton("前进 (Alt+→)", ICONS.forward, function () { history.forward(); }));
    box.appendChild(navButton("刷新 (F5)", ICONS.refresh, function () { location.reload(); }));
    box.appendChild(navButton("重启服务", ICONS.restart, restartBackend));

    host.insertBefore(box, host.firstChild);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", installNav);
  } else {
    installNav();
  }
  // Vuetify/Vue 的整块重渲染可能把注入的节点删掉；丢了就补回来。
  var observe = function () {
    if (!document.body) return;
    new MutationObserver(function () {
      installNav();
    }).observe(document.body, { childList: true, subtree: true });
  };
  if (document.body) observe();
  else document.addEventListener("DOMContentLoaded", observe);

  window.addEventListener("keydown", function (e) {
    if (!e.altKey) return;
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      history.back();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      history.forward();
    }
  });
})();
