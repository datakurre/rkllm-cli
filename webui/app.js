    (async function () {
      const STORAGE_KEY = "rkllm_pwa_state_v2";
      const IDB_NAME = "rkllm_webui_db";
      const IDB_VERSION = 1;
      let idbPromise = null;

      function openWebuiDb() {
        if (typeof indexedDB === "undefined") return Promise.resolve(null);
        if (idbPromise) return idbPromise;
        idbPromise = new Promise((resolve) => {
          try {
            const req = indexedDB.open(IDB_NAME, IDB_VERSION);
            req.onupgradeneeded = () => {
              const db = req.result;
              if (!db.objectStoreNames.contains("kv")) db.createObjectStore("kv");
              if (!db.objectStoreNames.contains("threads")) {
                db.createObjectStore("threads", { keyPath: "id" });
              }
              if (!db.objectStoreNames.contains("messages")) {
                const msgStore = db.createObjectStore("messages", { keyPath: "id" });
                msgStore.createIndex("thread_id", "thread_id", { unique: false });
              }
              if (!db.objectStoreNames.contains("outbox")) {
                const obStore = db.createObjectStore("outbox", { keyPath: "idempotency_key" });
                obStore.createIndex("thread_id", "thread_id", { unique: false });
              }
              if (!db.objectStoreNames.contains("blobs")) {
                db.createObjectStore("blobs", { keyPath: "id" });
              }
            };
            req.onsuccess = () => resolve(req.result);
            req.onerror = () => resolve(null);
          } catch (_) {
            resolve(null);
          }
        });
        return idbPromise;
      }

      async function idbLoadAppState() {
        const db = await openWebuiDb();
        if (!db) return null;
        return new Promise((resolve) => {
          try {
            const tx = db.transaction(["kv"], "readonly");
            const req = tx.objectStore("kv").get("state");
            req.onsuccess = () => resolve(req.result || null);
            req.onerror = () => resolve(null);
          } catch (_) {
            resolve(null);
          }
        });
      }

      const SESSION_API_KEY_STORAGE = "rkllm_session_api_key";
      let initialHarnessToken = (
        (document.querySelector('meta[name="rkllm-harness-token"]') || {}).getAttribute
          ? document.querySelector('meta[name="rkllm-harness-token"]').getAttribute("content")
          : ""
      ) || "";
      initialHarnessToken = initialHarnessToken.trim();
      let initialSessionApiKey = "";
      try {
        initialSessionApiKey = sessionStorage.getItem(SESSION_API_KEY_STORAGE) || "";
      } catch (_) {
        initialSessionApiKey = "";
      }

      let saved = await idbLoadAppState();
      if (!saved) {
        try {
          const rawV2 = localStorage.getItem(STORAGE_KEY);
          const rawV1 = localStorage.getItem("rkllm_pwa_state_v1");
          const raw = rawV2 || rawV1;
          if (raw) {
            saved = JSON.parse(raw);
            if (!rawV2 && saved && saved.settings && saved.settings.rememberApiKey !== true) {
              const migrated = {
                ...saved,
                settings: { ...saved.settings, apiKey: "" }
              };
              try {
                localStorage.setItem(STORAGE_KEY, JSON.stringify(migrated));
              } catch (_) {}
            }
          }
          if (rawV1 !== null) {
            localStorage.removeItem("rkllm_pwa_state_v1");
          }
        } catch (_) {
          saved = null;
        }
      } else {
        try {
          if (localStorage.getItem("rkllm_pwa_state_v1") !== null) {
            localStorage.removeItem("rkllm_pwa_state_v1");
          }
        } catch (_) {}
      }
      if (saved && saved.settings && typeof saved.settings.apiKey === "string") {
        const storedKey = saved.settings.apiKey.trim();
        if (storedKey && !initialSessionApiKey) {
          initialSessionApiKey = storedKey;
          try {
            sessionStorage.setItem(SESSION_API_KEY_STORAGE, storedKey);
          } catch (_) {}
        }
        if (saved.settings.rememberApiKey !== true && storedKey) {
          saved = {
            ...saved,
            settings: { ...saved.settings, apiKey: "" }
          };
          try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(saved));
          } catch (_) {}
        }
      }

      const browserLanguages = Array.from(
        (navigator.languages && navigator.languages.length > 0)
          ? navigator.languages
          : [navigator.language || "en"]
      );
      function resolveLang(langPref) {
        const pref = String(langPref || "auto").trim().toLowerCase();
        if (pref === "fi") return "fi";
        if (pref === "en") return "en";
        for (const tag of browserLanguages) {
          const lower = String(tag || "").trim().toLowerCase();
          if (lower === "fi" || lower.startsWith("fi-") || lower.startsWith("fi_")) return "fi";
          if (lower === "en" || lower.startsWith("en-") || lower.startsWith("en_")) return "en";
        }
        return "en";
      }
      function applyLanguage(langPref) {
        document.documentElement.lang = resolveLang(langPref);
      }
      applyLanguage(saved && saved.settings && saved.settings.language);

      const colorSchemeMedia = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;
      function applyTheme(themeVal) {
        const mode = (themeVal === "light" || themeVal === "dark" || themeVal === "auto") ? themeVal : "auto";
        document.documentElement.setAttribute("data-theme", mode);
        const isLight = mode === "light" || (mode === "auto" && colorSchemeMedia && colorSchemeMedia.matches);
        const metaTheme = document.querySelector('meta[name="theme-color"]');
        if (metaTheme) {
          metaTheme.setAttribute("content", isLight ? "#f6f8fa" : "#0d1117");
        }
      }
      applyTheme(saved && saved.settings && saved.settings.theme);
      if (colorSchemeMedia && colorSchemeMedia.addEventListener) {
        colorSchemeMedia.addEventListener("change", () => {
          if ((document.documentElement.getAttribute("data-theme") || "auto") === "auto") {
            applyTheme("auto");
          }
        });
      }

      const MAX_EVENT_LOG = 300;
      const eventLog = [];
      function recordEvent(level, args) {
        const serialized = args.map((a) => {
          if (a instanceof Error) return a.message || String(a);
          if (typeof a === "string") return a;
          try { return JSON.parse(JSON.stringify(a)); } catch (_) { return String(a); }
        });
        eventLog.push({ ts: new Date().toISOString(), level, data: serialized });
        if (eventLog.length > MAX_EVENT_LOG) eventLog.shift();
      }
      const log = (...args) => { recordEvent("info", args); console.info("[rkllm-webui]", ...args); };
      const warn = (...args) => { recordEvent("warn", args); console.warn("[rkllm-webui]", ...args); };
      const logErr = (...args) => { recordEvent("error", args); console.error("[rkllm-webui]", ...args); };

      log("init", {
        hasSavedState: Boolean(saved),
        conversations: saved && Array.isArray(saved.conversations) ? saved.conversations.length : 0
      });

      function getCurrentDateLabel() {
        try {
          const now = new Date();
          const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
          const parts = new Intl.DateTimeFormat("en-CA", {
            timeZone: tz,
            year: "numeric",
            month: "2-digit",
            day: "2-digit",
            weekday: "long"
          }).formatToParts(now);
          const get = (t) => (parts.find((p) => p.type === t) || {}).value || "";
          const weekday = get("weekday");
          const y = get("year");
          const m = get("month");
          const d = get("day");
          if (weekday && y && m && d) {
            return `${weekday}, ${y}-${m}-${d} (${tz})`;
          }
        } catch (_) {}
        const d = new Date();
        return d.toISOString().slice(0, 10) + " (UTC)";
      }

      function getTodayStartMs() {
        const d = new Date();
        d.setHours(0, 0, 0, 0);
        return d.getTime();
      }

      function triggerHaptic(ms) {
        try {
          if (navigator.vibrate) navigator.vibrate(ms);
        } catch (_) {}
      }

      const app = Elm.Main.init({
        node: document.getElementById("elm-root"),
        flags: {
          savedState: saved,
          nowMs: Date.now(),
          todayStartMs: getTodayStartMs(),
          currentDateLabel: getCurrentDateLabel(),
          browserLanguages,
          harnessToken: initialHarnessToken,
          sessionApiKey: initialSessionApiKey
        }
      });

      function autoResizeComposer() {
        const ta = document.getElementById("composer-input");
        if (!ta) return;
        if (!ta.value) {
          ta.style.height = "";
          return;
        }
        const isMobile = window.innerWidth <= 640;
        const maxH = isMobile ? Math.max(140, Math.round(window.innerHeight * 0.38)) : 200;
        ta.style.height = "0px";
        ta.style.height = Math.min(ta.scrollHeight, maxH) + "px";
      }
      function scheduleAutoResizeComposer() {
        requestAnimationFrame(() => autoResizeComposer());
      }
      for (const evName of ["input", "change", "keyup", "compositionend"]) {
        document.addEventListener(evName, (ev) => {
          if (ev.target && ev.target.id === "composer-input") {
            autoResizeComposer();
            scheduleAutoResizeComposer();
          }
        }, true);
      }
      window.addEventListener("resize", scheduleAutoResizeComposer);

      // --- Swipe-left-to-delete for sidebar chat rows (unified touch + non-touch pointer) ---
      const SWIPE_REVEAL_WIDTH = 84;
      const SWIPE_SLOP = 8;
      let activeSwipe = null;
      let openSwipeWrap = null;
      let suppressSwipeClickUntil = 0;
      const swipeCloseTimers = new WeakMap();
      let activeDrawerSwipe = null;
      let suppressDrawerClickUntil = 0;

      function closestElement(node) {
        if (node instanceof Element) return node;
        return node && node.parentElement ? node.parentElement : null;
      }

      function findChatSwipeWrap(target, clientY) {
        if (!target || !target.closest) return null;
        const direct = target.closest(".chat-item-swipe");
        if (direct) return direct;
        const chatList = target.closest(".chat-list");
        if (!chatList || typeof clientY !== "number") return null;
        const wraps = chatList.querySelectorAll(".chat-item-swipe");
        for (let i = 0; i < wraps.length; i++) {
          const rect = wraps[i].getBoundingClientRect();
          if (clientY >= rect.top - 4 && clientY <= rect.bottom + 4) {
            return wraps[i];
          }
        }
        return null;
      }

      function clearDrawerDragStyles(s) {
        if (!s) return;
        if (s.sidebar) {
          delete s.sidebar.dataset.drawerDragging;
          s.sidebar.style.removeProperty("--drawer-x");
        }
        if (s.backdrop) {
          delete s.backdrop.dataset.drawerDragging;
          s.backdrop.style.removeProperty("--drawer-backdrop-opacity");
        }
      }

      function closeSwipeItem(wrap) {
        if (!wrap) return;
        const prevTimer = swipeCloseTimers.get(wrap);
        if (prevTimer) {
          clearTimeout(prevTimer);
          swipeCloseTimers.delete(wrap);
        }
        if (openSwipeWrap === wrap) {
          openSwipeWrap = null;
        }
        if (!wrap.dataset.swipeState) {
          wrap.style.removeProperty("--swipe-x");
          return;
        }
        wrap.dataset.swipeState = "closing";
        wrap.style.setProperty("--swipe-x", "0px");
        const timer = setTimeout(() => {
          swipeCloseTimers.delete(wrap);
          if (wrap.dataset.swipeState === "closing") {
            delete wrap.dataset.swipeState;
            wrap.style.removeProperty("--swipe-x");
          }
        }, 220);
        swipeCloseTimers.set(wrap, timer);
      }

      function beginChatSwipe(wrap, info) {
        if (activeDrawerSwipe) {
          clearDrawerDragStyles(activeDrawerSwipe);
          activeDrawerSwipe = null;
        }
        const prevTimer = swipeCloseTimers.get(wrap);
        if (prevTimer) {
          clearTimeout(prevTimer);
          swipeCloseTimers.delete(wrap);
        }
        const wasOpen = wrap.dataset.swipeState === "open";
        const width = wrap.getBoundingClientRect().width || 280;
        const baseOffset = wasOpen ? -SWIPE_REVEAL_WIDTH : 0;
        activeSwipe = {
          wrap,
          chatId: wrap.dataset.chatId || "",
          inputKind: info.inputKind,
          pointerId: info.pointerId !== undefined ? info.pointerId : null,
          touchId: info.touchId !== undefined ? info.touchId : null,
          startX: info.clientX,
          startY: info.clientY,
          startTime: performance.now(),
          wasOpen,
          baseOffset,
          currentOffset: baseOffset,
          width,
          locked: null,
          wasArmed: false
        };
      }

      function updateChatSwipe(clientX, clientY, ev, pointerCaptureId) {
        if (!activeSwipe) return;
        const dx = clientX - activeSwipe.startX;
        const dy = clientY - activeSwipe.startY;

        if (activeSwipe.locked === null) {
          if (Math.hypot(dx, dy) < SWIPE_SLOP) return;
          if (Math.abs(dy) > Math.abs(dx) * 1.1 || (!activeSwipe.wasOpen && dx > 0)) {
            activeSwipe.locked = "vertical";
            return;
          }
          activeSwipe.locked = "horizontal";
          if (pointerCaptureId !== null && pointerCaptureId !== undefined) {
            try {
              activeSwipe.wrap.setPointerCapture(pointerCaptureId);
            } catch (_) {}
          }
        }

        if (activeSwipe.locked !== "horizontal") return;
        if (ev && ev.cancelable) ev.preventDefault();

        const offset = Math.max(-activeSwipe.width, Math.min(0, activeSwipe.baseOffset + dx));
        activeSwipe.currentOffset = offset;
        activeSwipe.wrap.style.setProperty("--swipe-x", offset.toFixed(1) + "px");

        const deleteThreshold = Math.max(132, activeSwipe.width * 0.48);
        const armed = -offset >= deleteThreshold;
        activeSwipe.wrap.dataset.swipeState = armed ? "armed" : "dragging";
        if (armed && !activeSwipe.wasArmed) {
          activeSwipe.wasArmed = true;
          triggerHaptic(10);
        } else if (!armed) {
          activeSwipe.wasArmed = false;
        }
      }

      function finishChatSwipe(finalX, cancelled, pointerIdToRelease) {
        if (!activeSwipe) return;
        const s = activeSwipe;
        activeSwipe = null;
        if (pointerIdToRelease !== null && pointerIdToRelease !== undefined) {
          try {
            if (s.wrap.hasPointerCapture && s.wrap.hasPointerCapture(pointerIdToRelease)) {
              s.wrap.releasePointerCapture(pointerIdToRelease);
            }
          } catch (_) {}
        }

        if (cancelled) {
          if (s.locked === "horizontal" || s.wasOpen) {
            closeSwipeItem(s.wrap);
          }
          return;
        }

        if (s.locked === "horizontal") {
          suppressSwipeClickUntil = performance.now() + 350;
          const dt = Math.max(1, performance.now() - s.startTime);
          const vx = (finalX - s.startX) / dt;
          const deleteThreshold = Math.max(132, s.width * 0.48);
          const fastDelete =
            (!s.wasOpen && s.currentOffset <= -80 && vx <= -0.65) ||
            (s.wasOpen && s.currentOffset <= -deleteThreshold * 0.85 && vx <= -0.5);

          if (-s.currentOffset >= deleteThreshold || fastDelete) {
            s.wrap.dataset.swipeState = "deleting";
            s.wrap.style.setProperty("--swipe-x", (-s.width).toFixed(1) + "px");
            if (openSwipeWrap === s.wrap) openSwipeWrap = null;
            log("chat swipe delete", { chatId: s.chatId });
            setTimeout(() => {
              if (app.ports.onSwipeDelete && s.chatId) {
                app.ports.onSwipeDelete.send(s.chatId);
              }
              setTimeout(() => {
                if (s.wrap.isConnected && s.wrap.dataset.swipeState === "deleting") {
                  closeSwipeItem(s.wrap);
                }
              }, 300);
            }, 170);
          } else if (
            -s.currentOffset >= SWIPE_REVEAL_WIDTH * 0.45 ||
            (!s.wasOpen && s.currentOffset <= -24 && vx <= -0.35)
          ) {
            s.wrap.dataset.swipeState = "open";
            s.wrap.style.setProperty("--swipe-x", -SWIPE_REVEAL_WIDTH + "px");
            openSwipeWrap = s.wrap;
          } else {
            closeSwipeItem(s.wrap);
          }
        } else if (s.wasOpen && s.locked === null) {
          suppressSwipeClickUntil = performance.now() + 350;
          closeSwipeItem(s.wrap);
        }
      }

      document.addEventListener("pointerdown", (ev) => {
        if (ev.pointerType === "touch") return;
        if (ev.isPrimary === false) return;
        if (ev.pointerType === "mouse" && ev.button !== 0) return;

        if (openSwipeWrap && !openSwipeWrap.isConnected) {
          openSwipeWrap = null;
        }
        const target = closestElement(ev.target);
        const wrap = findChatSwipeWrap(target, ev.clientY);
        if (openSwipeWrap && openSwipeWrap !== wrap) {
          closeSwipeItem(openSwipeWrap);
        }
        if (!wrap) return;
        if (wrap.dataset.swipeDisabled === "true" || wrap.dataset.swipeState === "deleting") {
          return;
        }
        if (target && target.closest(".chat-item-swipe-action")) {
          if (openSwipeWrap === wrap) openSwipeWrap = null;
          return;
        }
        beginChatSwipe(wrap, {
          inputKind: "pointer",
          pointerId: ev.pointerId,
          clientX: ev.clientX,
          clientY: ev.clientY
        });
      });

      document.addEventListener("pointermove", (ev) => {
        if (ev.pointerType === "touch") return;
        if (!activeSwipe || activeSwipe.inputKind !== "pointer" || ev.pointerId !== activeSwipe.pointerId) return;
        updateChatSwipe(ev.clientX, ev.clientY, ev, ev.pointerId);
      });

      document.addEventListener("pointerup", (ev) => {
        if (ev.pointerType === "touch") return;
        if (!activeSwipe || activeSwipe.inputKind !== "pointer" || ev.pointerId !== activeSwipe.pointerId) return;
        finishChatSwipe(ev.clientX, false, ev.pointerId);
      });

      document.addEventListener("pointercancel", (ev) => {
        if (ev.pointerType === "touch") return;
        if (!activeSwipe || activeSwipe.inputKind !== "pointer" || ev.pointerId !== activeSwipe.pointerId) return;
        finishChatSwipe(ev.clientX, true, ev.pointerId);
      });

      document.addEventListener("click", (ev) => {
        const target = closestElement(ev.target);
        if (
          performance.now() < suppressSwipeClickUntil &&
          target &&
          target.closest(".chat-item-swipe") &&
          !target.closest(".chat-item-swipe-action")
        ) {
          ev.preventDefault();
          ev.stopPropagation();
          suppressSwipeClickUntil = 0;
        }
      }, true);

      document.addEventListener("scroll", (ev) => {
        if (openSwipeWrap && ev.target && ev.target.classList && ev.target.classList.contains("chat-list")) {
          closeSwipeItem(openSwipeWrap);
        }
      }, true);

      // --- Interactive swipe-to-open & swipe-to-close for sidebar drawer ---
      function hasHorizontallyScrollableAncestor(target, stopEl) {
        let node = closestElement(target);
        while (node && node !== stopEl) {
          const ox = window.getComputedStyle(node).overflowX;
          if (
            (ox === "auto" || ox === "scroll" || ox === "overlay") &&
            node.scrollWidth > node.clientWidth + 2 &&
            node.scrollLeft > 2
          ) {
            return true;
          }
          node = node.parentElement;
        }
        return false;
      }

      function findTouchById(touchList, id) {
        if (!touchList) return null;
        for (let i = 0; i < touchList.length; i++) {
          if (touchList[i].identifier === id) return touchList[i];
        }
        return null;
      }

      document.addEventListener("touchstart", (ev) => {
        if (!ev.touches || ev.touches.length !== 1) {
          if (activeSwipe && activeSwipe.inputKind === "touch") {
            finishChatSwipe(activeSwipe.startX, true, null);
          }
          if (activeDrawerSwipe) {
            clearDrawerDragStyles(activeDrawerSwipe);
            activeDrawerSwipe = null;
          }
          return;
        }

        const touch = ev.touches[0];
        const target = closestElement(ev.target);
        if (!target) return;

        if (openSwipeWrap && !openSwipeWrap.isConnected) {
          openSwipeWrap = null;
        }
        const chatWrap = findChatSwipeWrap(target, touch.clientY);
        let dismissedOpenSwipe = false;
        if (openSwipeWrap && openSwipeWrap !== chatWrap) {
          closeSwipeItem(openSwipeWrap);
          dismissedOpenSwipe = true;
        }
        if (chatWrap) {
          if (chatWrap.dataset.swipeDisabled !== "true" && chatWrap.dataset.swipeState !== "deleting") {
            if (target.closest(".chat-item-swipe-action")) {
              if (openSwipeWrap === chatWrap) openSwipeWrap = null;
              return;
            }
            beginChatSwipe(chatWrap, {
              inputKind: "touch",
              touchId: touch.identifier,
              clientX: touch.clientX,
              clientY: touch.clientY
            });
          }
          return;
        }
        if (dismissedOpenSwipe || activeSwipe) return;

        if (document.querySelector(".shortcut-modal-backdrop, .sheet-backdrop, .lightbox-backdrop")) return;
        const sel = window.getSelection ? window.getSelection() : null;
        if (sel && !sel.isCollapsed && String(sel).length > 0) return;

        const sidebar = document.getElementById("sidebar-drawer");
        const backdrop = document.getElementById("sidebar-backdrop");
        const mainEl = document.getElementById("main-content");
        if (!sidebar || !backdrop) return;

        const wasOpen = sidebar.classList.contains("open");
        if (wasOpen) {
          if (openSwipeWrap) return;
          if (target.closest(".chat-panel, .chat-list, .chat-item-swipe")) return;
          if (target.closest("input, textarea, select, [contenteditable='true'], [contenteditable='']")) {
            return;
          }
          if (!sidebar.contains(target) && !backdrop.contains(target)) return;
        } else {
          if (!mainEl || !mainEl.contains(target)) return;
          if (target.closest("input, textarea, select, [contenteditable='true'], [contenteditable=''], audio, video, [data-ptt='true'], .chat-tabs")) {
            return;
          }
          if (hasHorizontallyScrollableAncestor(target, mainEl)) return;
        }

        const drawerWidth = sidebar.getBoundingClientRect().width || 300;
        activeDrawerSwipe = {
          sidebar,
          backdrop,
          wasOpen,
          drawerWidth,
          startX: touch.clientX,
          startY: touch.clientY,
          lastX: touch.clientX,
          lastT: performance.now(),
          vx: 0,
          progress: wasOpen ? 1 : 0,
          locked: null,
          crossedSnap: false
        };
      }, { passive: true });

      document.addEventListener("touchmove", (ev) => {
        if (activeSwipe && activeSwipe.inputKind === "touch") {
          if (!ev.touches || ev.touches.length !== 1) {
            finishChatSwipe(activeSwipe.startX, true, null);
            return;
          }
          const touch = findTouchById(ev.touches, activeSwipe.touchId) || ev.touches[0];
          updateChatSwipe(touch.clientX, touch.clientY, ev, null);
          return;
        }
        if (activeSwipe) return;

        const s = activeDrawerSwipe;
        if (!s) return;
        if (!ev.touches || ev.touches.length !== 1) {
          clearDrawerDragStyles(s);
          activeDrawerSwipe = null;
          return;
        }
        const touch = ev.touches[0];
        const x = touch.clientX;
        const y = touch.clientY;
        const dx = x - s.startX;
        const dy = y - s.startY;
        const now = performance.now();
        const dt = now - s.lastT;
        if (dt >= 8) {
          s.vx = (x - s.lastX) / dt;
          s.lastX = x;
          s.lastT = now;
        }

        if (s.locked === null) {
          if (Math.hypot(dx, dy) < 12) return;
          if (Math.abs(dy) * 1.25 > Math.abs(dx) || (!s.wasOpen && dx < 0) || (s.wasOpen && dx > 0)) {
            activeDrawerSwipe = null;
            return;
          }
          s.locked = "horizontal";
          s.sidebar.dataset.drawerDragging = "true";
          s.backdrop.dataset.drawerDragging = "true";
          if (!s.wasOpen && document.activeElement && document.activeElement.id === "composer-input") {
            document.activeElement.blur();
          }
        }

        if (s.locked !== "horizontal") return;
        if (ev.cancelable) ev.preventDefault();

        const rawProgress = s.wasOpen ? (1 + dx / s.drawerWidth) : (dx / s.drawerWidth);
        const progress = Math.max(0, Math.min(1, rawProgress));
        s.progress = progress;
        const translatePx = -s.drawerWidth * (1 - progress);
        s.sidebar.style.setProperty("--drawer-x", translatePx.toFixed(1) + "px");
        s.backdrop.style.setProperty("--drawer-backdrop-opacity", progress.toFixed(3));

        const pastThreshold = s.wasOpen ? progress <= 0.65 : progress >= 0.35;
        if (pastThreshold && !s.crossedSnap) {
          s.crossedSnap = true;
          triggerHaptic(8);
        } else if (!pastThreshold) {
          s.crossedSnap = false;
        }
      }, { passive: false });

      function finishDrawerSwipe(cancelled) {
        const s = activeDrawerSwipe;
        if (!s) return;
        activeDrawerSwipe = null;
        clearDrawerDragStyles(s);
        if (s.locked !== "horizontal") return;
        suppressDrawerClickUntil = performance.now() + 300;
        if (cancelled) return;
        const shouldOpen = s.wasOpen
          ? !(s.progress <= 0.65 || s.vx <= -0.45)
          : (s.progress >= 0.35 || s.vx >= 0.45);
        if (shouldOpen !== s.wasOpen && app.ports.onSidebarSwipe) {
          app.ports.onSidebarSwipe.send(shouldOpen);
        }
      }

      function handleTouchEndOrCancel(ev, cancelled) {
        if (activeSwipe && activeSwipe.inputKind === "touch") {
          const touch = findTouchById(ev.changedTouches, activeSwipe.touchId);
          if (touch || cancelled) {
            finishChatSwipe(touch ? touch.clientX : activeSwipe.startX, cancelled, null);
          }
        }
        finishDrawerSwipe(cancelled);
      }

      document.addEventListener("touchend", (ev) => handleTouchEndOrCancel(ev, false), { passive: true });
      document.addEventListener("touchcancel", (ev) => handleTouchEndOrCancel(ev, true), { passive: true });

      document.addEventListener("click", (ev) => {
        if (performance.now() < suppressDrawerClickUntil) {
          ev.preventDefault();
          ev.stopPropagation();
          suppressDrawerClickUntil = 0;
        }
      }, true);

      let activeController = null;
      let activeToolFetchController = null;
      let currentApiKey = (saved && saved.settings && typeof saved.settings.apiKey === "string")
        ? saved.settings.apiKey
        : "";
      let serverApiKeyRequired = null;

      const DATA_PNG_RE = /^data:image\/png;base64,[A-Za-z0-9+/=]+$/;
      const MAX_IMAGES = 4;
      const MAX_IMAGE_CHARS = 2 * 1024 * 1024;

      function sanitizeToolImages(list) {
        if (!Array.isArray(list)) return [];
        const safe = [];
        for (const item of list) {
          if (safe.length >= MAX_IMAGES) break;
          if (
            typeof item === "string" &&
            item.length <= MAX_IMAGE_CHARS &&
            DATA_PNG_RE.test(item)
          ) {
            safe.push(item);
          }
        }
        return safe;
      }

      const SAFE_DOWNLOAD_EXT_RE = /\.(png|jpg|jpeg|webp|gif|csv|tsv|txt|json|pdf|docx|xlsx|pptx|odt|ods|odp|zip)$/i;
      const SAFE_DATA_FILE_URL_RE = /^data:(?:image\/(?:png|jpeg|webp|gif)|text\/(?:csv|tab-separated-values|plain)|application\/(?:json|pdf|zip|octet-stream|vnd\.openxmlformats-officedocument\.[a-z0-9.-]+|vnd\.oasis\.opendocument\.[a-z0-9.-]+));base64,[A-Za-z0-9+/=]+$/i;
      function sanitizeDownloadFilename(rawName) {
        if (typeof rawName !== "string") return "";
        const cleaned = rawName
          .replace(/[\u0000-\u001f\u007f\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, "")
          .replace(/[\\/]/g, "")
          .trim();
        if (!cleaned || !SAFE_DOWNLOAD_EXT_RE.test(cleaned)) return "";
        return cleaned;
      }
      function sanitizeGeneratedFiles(list) {
        if (!Array.isArray(list)) return [];
        const safe = [];
        for (const item of list) {
          if (safe.length >= 6) break;
          if (!item || typeof item !== "object") continue;
          const name = sanitizeDownloadFilename(item.name);
          const dataUrl = typeof item.dataUrl === "string" ? item.dataUrl.trim() : "";
          const mime = typeof item.mime === "string" ? item.mime : "application/octet-stream";
          const size = Number(item.size) || 0;
          if (!name || !SAFE_DATA_FILE_URL_RE.test(dataUrl) || dataUrl.length > 14 * 1024 * 1024) {
            continue;
          }
          safe.push({ name, mime, size, dataUrl });
        }
        return safe;
      }

      function authHeaders(apiKeyOverride) {
        if (serverApiKeyRequired === false) {
          return {};
        }
        const key = (typeof apiKeyOverride === "string" ? apiKeyOverride : currentApiKey || "").trim();
        return key ? { "Authorization": "Bearer " + key } : {};
      }

      let currentHarnessToken = initialHarnessToken;
      let harnessTokenRefreshPromise = null;

      function harnessHeaders(apiKeyOverride) {
        const headers = authHeaders(apiKeyOverride);
        if (currentHarnessToken) {
          headers["X-RKLLM-Harness-Token"] = currentHarnessToken;
        }
        return headers;
      }

      async function refreshHarnessToken() {
        if (harnessTokenRefreshPromise) return harnessTokenRefreshPromise;
        harnessTokenRefreshPromise = (async () => {
          try {
            const resp = await fetch("/", { cache: "no-store", credentials: "same-origin" });
            if (!resp.ok) return false;
            const html = await resp.text();
            const match = html.match(/<meta\s+name="rkllm-harness-token"\s+content="([^"]+)"/i);
            if (match && match[1] && match[1].trim() && match[1].trim() !== currentHarnessToken) {
              currentHarnessToken = match[1].trim();
              const metaEl = document.querySelector('meta[name="rkllm-harness-token"]');
              if (metaEl) metaEl.setAttribute("content", currentHarnessToken);
              if (typeof app !== "undefined" && app && app.ports && app.ports.onHarnessToken) {
                app.ports.onHarnessToken.send(currentHarnessToken);
              }
              log("harness token refreshed");
              return true;
            }
          } catch (err) {
            warn("harness token refresh failed", err);
          } finally {
            harnessTokenRefreshPromise = null;
          }
          return false;
        })();
        return harnessTokenRefreshPromise;
      }

      async function fetchWithHarnessAuth(url, init, apiKeyOverride) {
        const opts = init ? { ...init } : {};
        const baseHeaders = opts.headers ? { ...opts.headers } : {};
        const key = serverApiKeyRequired === false
          ? ""
          : (typeof apiKeyOverride === "string" ? apiKeyOverride : currentApiKey || "").trim();
        let resp = await fetch(url, {
          ...opts,
          headers: { ...baseHeaders, ...harnessHeaders(apiKeyOverride) }
        });
        if (resp.status === 401 && !key && !(opts.signal && opts.signal.aborted)) {
          const refreshed = await refreshHarnessToken();
          if (refreshed && !(opts.signal && opts.signal.aborted)) {
            resp = await fetch(url, {
              ...opts,
              headers: { ...baseHeaders, ...harnessHeaders(apiKeyOverride) }
            });
          }
        }
        return resp;
      }

      // --- Null-origin WASM sandbox bridge ---
      const sandboxIframe = document.getElementById("wasm-sandbox");
      let sandboxReady = false;
      const sandboxReadyQueue = [];
      const pendingSandboxJobs = new Map();
      const MAX_PYODIDE_ASSETS_PER_JOB = 64;
      function nextSandboxJobId() {
        if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
          return crypto.randomUUID();
        }
        const buf = new Uint32Array(4);
        crypto.getRandomValues(buf);
        return Array.from(buf, (n) => n.toString(16).padStart(8, "0")).join("-");
      }
      let cachedPyodideCore = null;
      let cachedDocsBundle = null;
      let pyodideWorkerInitialized = false;
      let docsWorkerInitialized = false;
      const binaryAttachments = new Map();
      const parsedDocuments = new Map();

      function whenSandboxReady() {
        if (sandboxReady) return Promise.resolve();
        return new Promise((resolve) => sandboxReadyQueue.push(resolve));
      }

      window.addEventListener("message", async (event) => {
        if (event.source !== sandboxIframe.contentWindow) return;
        const msg = event.data;
        if (!msg) return;

        if (msg.type === "sandbox-ready") {
          if (!sandboxReady) {
            sandboxReady = true;
            log("sandbox iframe ready");
          }
          while (sandboxReadyQueue.length) {
            sandboxReadyQueue.shift()();
          }
          return;
        }

        if (msg.type === "sandbox-worker-reset") {
          if (msg.kind === "python") pyodideWorkerInitialized = false;
          if (msg.kind === "docs") docsWorkerInitialized = false;
          return;
        }

        if (msg.type === "sandbox-pyodide-asset-request") {
          const { proxyId, filename } = msg;
          const t0 = performance.now();
          let activePyJob = null;
          for (const job of pendingSandboxJobs.values()) {
            if (job && job.kind === "run-python") {
              activePyJob = job;
              break;
            }
          }
          if (!activePyJob) {
            warn("blocked unprompted pyodide asset request", filename);
            sandboxIframe.contentWindow.postMessage({
              type: "sandbox-pyodide-asset-response",
              proxyId,
              ok: false,
              error: "No active Python sandbox job"
            }, "*");
            return;
          }
          activePyJob.pyodideAssets = (activePyJob.pyodideAssets || 0) + 1;
          if (activePyJob.pyodideAssets > MAX_PYODIDE_ASSETS_PER_JOB) {
            warn("pyodide asset request cap exceeded", filename);
            sandboxIframe.contentWindow.postMessage({
              type: "sandbox-pyodide-asset-response",
              proxyId,
              ok: false,
              error: "Pyodide asset request limit exceeded"
            }, "*");
            return;
          }
          if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,180}$/.test(filename) || filename.includes("..")) {
            warn("blocked invalid pyodide asset request", filename);
            sandboxIframe.contentWindow.postMessage({
              type: "sandbox-pyodide-asset-response",
              proxyId,
              ok: false,
              error: "Invalid Pyodide asset filename"
            }, "*");
            return;
          }
          try {
            const resp = await fetchWithHarnessAuth(
              "/vendor/pyodide/" + encodeURIComponent(filename),
              {}
            );
            if (!resp.ok) {
              throw new Error("HTTP " + resp.status + " fetching " + filename);
            }
            const bytes = await resp.arrayBuffer();
            log("pyodide asset fetched", {
              filename,
              bytes: bytes.byteLength,
              ms: Math.round(performance.now() - t0)
            });
            sandboxIframe.contentWindow.postMessage({
              type: "sandbox-pyodide-asset-response",
              proxyId,
              ok: true,
              bytes
            }, "*", [bytes]);
          } catch (err) {
            logErr("pyodide asset fetch failed", filename, err);
            sandboxIframe.contentWindow.postMessage({
              type: "sandbox-pyodide-asset-response",
              proxyId,
              ok: false,
              error: (err && err.message) ? err.message : String(err)
            }, "*");
          }
          return;
        }

        if (msg.type === "sandbox-result") {
          const pending = pendingSandboxJobs.get(msg.id);
          if (!pending) return;
          pendingSandboxJobs.delete(msg.id);
          pending.resolve(msg);
        }
      });

      function pingSandbox() {
        if (!sandboxReady && sandboxIframe && sandboxIframe.contentWindow) {
          sandboxIframe.contentWindow.postMessage({ type: "sandbox-ping" }, "*");
        }
      }
      sandboxIframe.addEventListener("load", pingSandbox);
      pingSandbox();

      async function loadPyodideCoreAssets(apiKey) {
        if (cachedPyodideCore) return cachedPyodideCore;
        const t0 = performance.now();
        const names = [
          "pyodide.js",
          "pyodide.asm.mjs",
          "pyodide.asm.wasm",
          "python_stdlib.zip",
          "pyodide-lock.json"
        ];
        const fetched = await Promise.all(
          names.map(async (name) => {
            const resp = await fetchWithHarnessAuth("/vendor/pyodide/" + name, {}, apiKey);
            if (!resp.ok) {
              throw new Error("Failed to load Pyodide core asset " + name + " (HTTP " + resp.status + ")");
            }
            return [name, await resp.arrayBuffer()];
          })
        );
        const totalBytes = fetched.reduce((sum, [, buf]) => sum + buf.byteLength, 0);
        log("pyodide core loaded", {
          files: names.length,
          totalBytes,
          ms: Math.round(performance.now() - t0)
        });
        cachedPyodideCore = Object.fromEntries(fetched);
        return cachedPyodideCore;
      }

      async function loadDocsParserBundle() {
        if (cachedDocsBundle) return cachedDocsBundle;
        const t0 = performance.now();
        const resp = await fetch("/vendor/docs/docs-parser.js");
        if (!resp.ok) {
          throw new Error("Document parser bundle unavailable on server (HTTP " + resp.status + ")");
        }
        const text = await resp.text();
        log("docs parser bundle loaded", {
          chars: text.length,
          ms: Math.round(performance.now() - t0)
        });
        cachedDocsBundle = text;
        return cachedDocsBundle;
      }

      function escapeDocContent(text) {
        return String(text || "").replace(/<\/untrusted_document_content\s*>/gi, "&lt;/untrusted_document_content&gt;");
      }

      function wrapDocOutput(filename, sectionLabel, text, truncated) {
        const safeName = String(filename || "").replace(/["<>\r\n]/g, "");
        const safeSec = String(sectionLabel || "").replace(/["<>\r\n]/g, "");
        const note = truncated ? "\n\n[Truncated]" : "";
        return (
          '<untrusted_document_content file="' + safeName + '" section="' + safeSec + '">\n' +
          escapeDocContent(text) + note +
          "\n</untrusted_document_content>"
        );
      }

      function executeReadDocument(args, textFiles, maxChars) {
        const filename = String(args.file || args.filename || "").trim();
        if (!filename) {
          return { ok: false, output: "read_document requires a 'file' parameter." };
        }
        const doc = parsedDocuments.get(filename);
        const fallbackText = textFiles && typeof textFiles[filename] === "string" ? textFiles[filename] : null;
        if (!doc && fallbackText === null) {
          const avail = Array.from(new Set([...parsedDocuments.keys(), ...Object.keys(textFiles || {})]));
          return {
            ok: false,
            output: "Attached file not found: '" + filename + "'. Available files: " + (avail.join(", ") || "(none)")
          };
        }

        const defaultLimit = (typeof maxChars === "number" && maxChars >= 500) ? Math.floor(maxChars) : 12000;
        const maxDocLimit = defaultLimit >= 12000 ? 16000 : defaultLimit;
        const limit = Math.max(500, Math.min(maxDocLimit, Number(args.limit) || defaultLimit));
        const start = Math.max(0, Number(args.start) || 0);
        const sectionArg = args.section !== undefined && args.section !== null ? String(args.section).trim() : "";

        if (doc && Array.isArray(doc.sections) && doc.sections.length > 0) {
          let chosen = doc.sections;
          let label = "all (" + doc.sections.length + " " + (doc.unitLabel || "section") + "(s))";

          if (sectionArg) {
            const rangeMatch = /^(\d+)\s*-\s*(\d+)$/.exec(sectionArg);
            const singleNum = /^(\d+)$/.exec(sectionArg);
            if (rangeMatch) {
              const a = Math.max(1, parseInt(rangeMatch[1], 10));
              const b = Math.min(doc.sections.length, parseInt(rangeMatch[2], 10));
              chosen = doc.sections.slice(a - 1, Math.max(a - 1, b));
              label = (doc.unitLabel || "section") + "s " + a + "-" + b;
            } else if (singleNum) {
              const idx = parseInt(singleNum[1], 10) - 1;
              if (idx < 0 || idx >= doc.sections.length) {
                return {
                  ok: false,
                  output: "Section index out of range (" + sectionArg + "); file has " + doc.sections.length + " " + (doc.unitLabel || "section") + "(s)."
                };
              }
              chosen = [doc.sections[idx]];
              label = doc.sections[idx].name;
            } else {
              const lower = sectionArg.toLowerCase();
              const exact = doc.sections.filter((s) => s.name.toLowerCase() === lower);
              const partial = exact.length > 0 ? exact : doc.sections.filter((s) => s.name.toLowerCase().includes(lower));
              if (partial.length === 0) {
                return {
                  ok: false,
                  output: "Section '" + sectionArg + "' not found. Available: " + doc.sections.map((s) => s.name).slice(0, 30).join(", ")
                };
              }
              chosen = partial;
              label = partial.map((s) => s.name).join(", ");
            }
          }

          const combined = chosen.map((s) => "## " + s.name + "\n" + s.text).join("\n\n");
          const slice = combined.slice(start, start + limit);
          const truncated = start + limit < combined.length;
          return { ok: true, output: wrapDocOutput(filename, label, slice || "(empty)", truncated) };
        }

        const raw = fallbackText !== null ? fallbackText : (doc ? doc.extractedText || "" : "");
        const slice = raw.slice(start, start + limit);
        const truncated = start + limit < raw.length;
        return { ok: true, output: wrapDocOutput(filename, "offset " + start, slice || "(empty)", truncated) };
      }

      function executeSearchDocument(args, textFiles, maxChars) {
        const filename = String(args.file || args.filename || "").trim();
        const query = String(args.query || "").trim();
        if (!filename || !query) {
          return { ok: false, output: "search_document requires both 'file' and 'query' parameters." };
        }
        const doc = parsedDocuments.get(filename);
        const fallbackText = textFiles && typeof textFiles[filename] === "string" ? textFiles[filename] : null;
        if (!doc && fallbackText === null) {
          return { ok: false, output: "Attached file not found: '" + filename + "'." };
        }

        const needle = query.toLowerCase();
        const sections = (doc && Array.isArray(doc.sections) && doc.sections.length > 0)
          ? doc.sections
          : [{ name: "Text", text: fallbackText !== null ? fallbackText : (doc ? doc.extractedText || "" : "") }];

        const hits = [];
        const outLimit = (typeof maxChars === "number" && maxChars >= 500) ? Math.floor(maxChars) : 14000;
        const MAX_HITS = outLimit <= 4000 ? 12 : 25;
        let totalChars = 0;
        const MAX_SEARCH_CHARS = outLimit >= 12000 ? 14000 : outLimit;

        for (const sec of sections) {
          const lines = (sec.text || "").split(/\r?\n/);
          for (let i = 0; i < lines.length; i++) {
            if (lines[i].toLowerCase().includes(needle)) {
              const snippet = "[" + sec.name + ", line " + (i + 1) + "] " + lines[i].slice(0, 320);
              if (totalChars + snippet.length > MAX_SEARCH_CHARS || hits.length >= MAX_HITS) {
                hits.push("... (more matches omitted)");
                return {
                  ok: true,
                  output: wrapDocOutput(filename, "search: " + query, hits.join("\n"), true)
                };
              }
              hits.push(snippet);
              totalChars += snippet.length + 1;
            }
          }
        }

        if (hits.length === 0) {
          return { ok: true, output: wrapDocOutput(filename, "search: " + query, "No matches found for '" + query + "'.", false) };
        }
        return { ok: true, output: wrapDocOutput(filename, "search: " + query, hits.join("\n"), false) };
      }

      function runInSandbox(payload, transferList) {
        return new Promise(async (resolve, reject) => {
          try {
            await whenSandboxReady();
            const id = nextSandboxJobId();
            pendingSandboxJobs.set(id, {
              resolve,
              reject,
              kind: payload && payload.type ? String(payload.type) : "",
              pyodideAssets: 0
            });
            sandboxIframe.contentWindow.postMessage({ ...payload, id }, "*", transferList || []);
          } catch (err) {
            reject(err);
          }
        });
      }

      function formatSandboxOutput(res, maxChars) {
        const parts = [];
        if (res.stdout && res.stdout.trim()) parts.push(res.stdout.trimEnd());
        if (res.result && res.result.trim()) parts.push("Result: " + res.result.trim());
        if (res.stderr && res.stderr.trim()) parts.push("stderr:\n" + res.stderr.trimEnd());
        if (res.error && res.error.trim()) parts.push("Error: " + res.error.trim());
        if (res.images && res.images.length > 0) {
          parts.push("[" + res.images.length + " chart image(s) rendered inline]");
        }
        if (res.files && res.files.length > 0) {
          const names = res.files.map((f) => {
            const fname = (f && f.name) ? f.name : "file";
            const sz = (f && typeof f.size === "number")
              ? (f.size < 1024 ? `${f.size} B` : `${Math.round(f.size / 1024)} KB`)
              : "";
            return sz ? `${fname} (${sz})` : fname;
          }).join(", ");
          parts.push("[Generated files ready for download: " + names + "]");
        }
        const joined = parts.length > 0 ? parts.join("\n\n") : "(no output)";
        if (typeof maxChars === "number" && maxChars >= 500 && joined.length > maxChars) {
          return joined.slice(0, maxChars) + "\n...[truncated]";
        }
        return joined;
      }

      // --- Unified bare-file staging (preserves original File bytes for batch upload & lossless EXIF download) ---
      const fileInput = document.getElementById("local-file-input");
      const photoInput = document.getElementById("local-photo-input");
      const dropOverlay = document.getElementById("drop-overlay");
      const MAX_TEXT_FILE_BYTES = 2 * 1024 * 1024;
      const MAX_DOC_FILE_BYTES = 15 * 1024 * 1024;
      const MAX_PHOTO_FILE_BYTES = 15 * 1024 * 1024;
      const PARSED_OFFICE_EXTS = new Set(["pdf", "docx", "pptx", "xlsx", "odt", "ods", "odp"]);
      const LEGACY_SERVER_DOC_EXTS = new Set(["doc", "ppt", "pps", "rtf", "wps", "wpd", "odg", "pub", "vsd", "vsdx", "xlsm", "xlsb"]);
      const IMAGE_EXT_TO_FORMAT = {
        jpg: "jpeg", jpeg: "jpeg", jpe: "jpeg", jfif: "jpeg",
        png: "png", apng: "png",
        webp: "webp",
        gif: "gif",
        bmp: "bmp", dib: "bmp",
        tif: "tiff", tiff: "tiff",
        heic: "heic", heif: "heif", hif: "heic",
        avif: "avif",
        jxl: "jxl",
        jp2: "jp2", j2k: "jp2",
        ico: "ico",
        dng: "dng", cr2: "cr2", nef: "nef", arw: "arw", orf: "orf", rw2: "rw2", raf: "raf", pef: "pef", srw: "srw"
      };
      const AUDIO_EXTS = new Set(["wav", "mp3", "m4a", "ogg", "opus", "flac", "webm", "aac", "oga"]);
      const stagedRawFiles = new Map(); // id -> { file: File, format: string, category: string, previewUrl: string }
      const originalChatPhotos = new Map(); // storageKey -> { file: File, name: string, format: string }
      let stagedSeq = 0;

      function splitTextSections(text) {
        const lines = text.split(/\r?\n/);
        const sections = [];
        const LINES_PER_SEC = 120;
        for (let i = 0; i < lines.length; i += LINES_PER_SEC) {
          const startLine = i + 1;
          const endLine = Math.min(lines.length, i + LINES_PER_SEC);
          sections.push({
            name: "Lines " + startLine + "-" + endLine,
            text: lines.slice(i, endLine).join("\n")
          });
        }
        return sections;
      }

      async function resizePhotoToDataUrl(file, maxEdge, quality) {
        const bitmap = await createImageBitmap(file);
        try {
          const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height));
          const w = Math.max(1, Math.round(bitmap.width * scale));
          const h = Math.max(1, Math.round(bitmap.height * scale));
          const canvas = document.createElement("canvas");
          canvas.width = w;
          canvas.height = h;
          const ctx = canvas.getContext("2d");
          ctx.drawImage(bitmap, 0, 0, w, h);
          return canvas.toDataURL("image/jpeg", quality);
        } finally {
          bitmap.close();
        }
      }

      function inferImageFormat(file, ext) {
        if (ext && IMAGE_EXT_TO_FORMAT[ext]) return IMAGE_EXT_TO_FORMAT[ext];
        const m = (file.type || "").toLowerCase();
        if (m === "image/jpeg") return "jpeg";
        if (m === "image/png") return "png";
        if (m === "image/webp") return "webp";
        if (m === "image/gif") return "gif";
        if (m === "image/avif") return "avif";
        if (m === "image/heic") return "heic";
        if (m === "image/heif") return "heif";
        if (m === "image/jxl") return "jxl";
        if (m === "image/tiff") return "tiff";
        if (m === "image/bmp") return "bmp";
        return "";
      }

      async function stageBareFiles(fileList) {
        const incoming = Array.from(fileList || []);
        if (!incoming.length) return;
        const stagedOut = [];
        const skipped = [];
        for (const f of incoming) {
          const fname = f.name || "file";
          const ext = fname.includes(".") ? (fname.split(".").pop() || "").toLowerCase() : "";
          const mime = (f.type || "").toLowerCase();
          if (ext === "svg" || mime === "image/svg+xml") {
            skipped.push({ name: fname, code: "read_error", detail: "SVG blocked" });
            continue;
          }
          const imgFmt = inferImageFormat(f, ext);
          let category = "text";
          let detectedFormat = ext || "txt";
          let chatCompatible = true;
          let previewUrl = "";

          if (imgFmt || mime.startsWith("image/")) {
            category = "image";
            detectedFormat = imgFmt || ext || "image";
            if (f.size <= MAX_PHOTO_FILE_BYTES) {
              try {
                previewUrl = await resizePhotoToDataUrl(f, 160, 0.72);
                chatCompatible = true;
              } catch (_) {
                chatCompatible = false;
              }
            } else {
              chatCompatible = false;
            }
          } else if (AUDIO_EXTS.has(ext) || mime.startsWith("audio/")) {
            category = "audio";
            detectedFormat = ext || "audio";
            chatCompatible = false;
          } else if (PARSED_OFFICE_EXTS.has(ext) || ext === "xls") {
            category = "document";
            detectedFormat = ext;
            chatCompatible = f.size <= MAX_DOC_FILE_BYTES;
          } else if (LEGACY_SERVER_DOC_EXTS.has(ext)) {
            category = "document";
            detectedFormat = ext;
            chatCompatible = false;
          } else {
            category = "text";
            detectedFormat = ext || "txt";
            chatCompatible = f.size <= MAX_TEXT_FILE_BYTES;
          }

          const id = "sf-" + (++stagedSeq);
          stagedRawFiles.set(id, { file: f, format: detectedFormat, category, previewUrl });
          stagedOut.push({
            id,
            name: fname,
            size: f.size || 0,
            category,
            format: detectedFormat,
            chatCompatible,
            previewUrl
          });
        }

        if (stagedOut.length > 0 && app.ports.onStagedFiles) {
          log("bare files staged", stagedOut.map((s) => ({ id: s.id, name: s.name, category: s.category, format: s.format, chatCompatible: s.chatCompatible })));
          app.ports.onStagedFiles.send(stagedOut);
        }
        if (skipped.length > 0 && app.ports.onFilesSkipped) {
          app.ports.onFilesSkipped.send(skipped);
        }
      }

      async function prepareStagedFilesForChat(req) {
        const ids = Array.isArray(req.ids) ? req.ids : [];
        const draft = typeof req.draft === "string" ? req.draft : "";
        const attached = [];
        const photos = [];
        const skipped = [];

        for (const id of ids) {
          const entry = stagedRawFiles.get(id);
          if (!entry) continue;
          const f = entry.file;
          const fname = f.name || "file";
          const ext = fname.includes(".") ? (fname.split(".").pop() || "").toLowerCase() : "";

          if (entry.category === "image") {
            if (photos.length >= 4) {
              skipped.push({ name: fname, code: "read_error", detail: "max 4 photos in chat" });
              continue;
            }
            if (f.size > MAX_PHOTO_FILE_BYTES) {
              skipped.push({ name: fname, code: "too_large_mb", detail: "15" });
              continue;
            }
            try {
              const dataUrl = await resizePhotoToDataUrl(f, 896, 0.85);
              const storageKey = "cp-" + Date.now() + "-" + Math.random().toString(36).slice(2, 8);
              originalChatPhotos.set(storageKey, { file: f, name: fname, format: entry.format });
              photos.push({ name: fname, dataUrl, format: entry.format, storageKey });
            } catch (err) {
              logErr("photo decode failed", fname, err);
              skipped.push({ name: fname, code: "read_error", detail: "" });
            }
          } else if (ext === "xls") {
            if (f.size > MAX_DOC_FILE_BYTES) {
              skipped.push({ name: fname, code: "too_large_mb", detail: "15" });
              continue;
            }
            try {
              const buf = await f.arrayBuffer();
              binaryAttachments.set(fname, buf);
              parsedDocuments.delete(fname);
              attached.push({
                name: fname,
                size: f.size,
                content: "",
                kind: "xls",
                summary: "legacy Excel (.xls) — mounted at /files/" + fname + " for Python WASM (pandas/calamine)",
                sectionCount: 0,
                sheetNames: [],
                isBinary: true,
                scanned: false
              });
            } catch (_) {
              skipped.push({ name: fname, code: "read_error", detail: "" });
            }
          } else if (PARSED_OFFICE_EXTS.has(ext)) {
            if (f.size > MAX_DOC_FILE_BYTES) {
              skipped.push({ name: fname, code: "too_large_mb", detail: "15" });
              continue;
            }
            try {
              const rawBuf = await f.arrayBuffer();
              binaryAttachments.set(fname, rawBuf);
              const payload = {
                type: "parse-doc",
                filename: fname,
                bytes: rawBuf.slice(0),
                timeoutMs: 20000
              };
              const transfer = [payload.bytes];
              if (!docsWorkerInitialized) {
                payload.bundleText = await loadDocsParserBundle();
                docsWorkerInitialized = true;
              }
              const res = await runInSandbox(payload, transfer);
              if (!res.ok || !res.doc) {
                throw new Error(res.error || "");
              }
              const doc = res.doc;
              parsedDocuments.set(fname, doc);
              attached.push({
                name: fname,
                size: f.size,
                content: (doc.extractedText || "").slice(0, 250000),
                kind: doc.kind || ext,
                summary: doc.summary || "",
                sectionCount: Array.isArray(doc.sections) ? doc.sections.length : 0,
                sheetNames: Array.isArray(doc.sheetNames) ? doc.sheetNames : [],
                isBinary: true,
                scanned: Boolean(doc.scanned)
              });
            } catch (err) {
              logErr("document parse failed", fname, err);
              skipped.push({ name: fname, code: "parse_error", detail: (err && err.message) ? err.message : "" });
            }
          } else if (entry.category === "text") {
            if (f.size > MAX_TEXT_FILE_BYTES) {
              skipped.push({ name: fname, code: "too_large_mb", detail: "2" });
              continue;
            }
            try {
              const text = await f.text();
              binaryAttachments.delete(fname);
              const sections = splitTextSections(text);
              parsedDocuments.set(fname, {
                kind: "text",
                summary: text.split(/\r?\n/).length + " line(s), " + text.length + " chars",
                sections,
                unitLabel: "block",
                sheetNames: [],
                scanned: false,
                extractedText: text
              });
              attached.push({
                name: fname,
                size: f.size,
                content: text,
                kind: "text",
                summary: text.split(/\r?\n/).length + " line(s)",
                sectionCount: sections.length,
                sheetNames: [],
                isBinary: false,
                scanned: false
              });
            } catch (_) {
              skipped.push({ name: fname, code: "read_error", detail: "" });
            }
          } else {
            skipped.push({ name: fname, code: "legacy_ext", detail: ext || entry.category });
          }
          stagedRawFiles.delete(id);
        }

        if (app.ports.onChatFilesPrepared) {
          app.ports.onChatFilesPrepared.send({
            draft,
            files: attached,
            photos,
            skipped
          });
        }
        setTimeout(autoResizeComposer, 0);
      }

      function parseContentDispositionFilename(headerVal, fallback) {
        if (!headerVal) return fallback;
        const utf8Match = headerVal.match(/filename\*\s*=\s*UTF-8''([^;\r\n]+)/i);
        if (utf8Match && utf8Match[1]) {
          try {
            return decodeURIComponent(utf8Match[1].trim());
          } catch (_) {}
        }
        const asciiMatch = headerVal.match(/filename\s*=\s*"([^"]+)"/i) || headerVal.match(/filename\s*=\s*([^;\r\n]+)/i);
        if (asciiMatch && asciiMatch[1]) {
          return asciiMatch[1].trim();
        }
        return fallback;
      }

      function triggerBlobDownload(blob, filename) {
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 5000);
      }

      fileInput.addEventListener("change", async () => {
        const list = Array.from(fileInput.files || []);
        fileInput.value = "";
        await stageBareFiles(list);
      });

      photoInput.addEventListener("change", async () => {
        const files = Array.from(photoInput.files || []);
        photoInput.value = "";
        await stageBareFiles(files);
      });

      window.addEventListener("paste", async (ev) => {
        if (!ev.clipboardData || !ev.clipboardData.files || ev.clipboardData.files.length === 0) return;
        const pasted = Array.from(ev.clipboardData.files);
        if (pasted.length > 0) {
          await stageBareFiles(pasted);
        }
      });

      // Drag-and-drop bare files anywhere onto the chat window
      let dragDepth = 0;
      window.addEventListener("dragenter", (ev) => {
        if (!ev.dataTransfer || !Array.from(ev.dataTransfer.types || []).includes("Files")) return;
        ev.preventDefault();
        dragDepth += 1;
        if (dropOverlay) dropOverlay.classList.add("active");
      });
      window.addEventListener("dragover", (ev) => {
        if (!ev.dataTransfer || !Array.from(ev.dataTransfer.types || []).includes("Files")) return;
        ev.preventDefault();
        ev.dataTransfer.dropEffect = "copy";
      });
      window.addEventListener("dragleave", () => {
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0 && dropOverlay) dropOverlay.classList.remove("active");
      });
      window.addEventListener("drop", async (ev) => {
        dragDepth = 0;
        if (dropOverlay) dropOverlay.classList.remove("active");
        if (!ev.dataTransfer || !ev.dataTransfer.files || ev.dataTransfer.files.length === 0) return;
        ev.preventDefault();
        await stageBareFiles(ev.dataTransfer.files);
      });

      if (app.ports.pickFiles) {
        app.ports.pickFiles.subscribe(() => fileInput.click());
      }

      if (app.ports.pickPhotos) {
        app.ports.pickPhotos.subscribe(() => photoInput.click());
      }

      if (app.ports.stagedFileAction) {
        app.ports.stagedFileAction.subscribe(async (req) => {
          if (!req || !req.action) return;
          if (req.action === "remove" && req.id) {
            stagedRawFiles.delete(req.id);
            return;
          }
          if (req.action === "clear") {
            stagedRawFiles.clear();
            return;
          }
          if (req.action === "prepare_for_chat") {
            await prepareStagedFilesForChat(req);
            return;
          }
          if (req.action === "reset_composer_height") {
            setTimeout(autoResizeComposer, 0);
            return;
          }
          if (req.action === "focus_element" && typeof req.id === "string" && req.id) {
            requestAnimationFrame(() => {
              const el = document.getElementById(req.id);
              if (el && typeof el.focus === "function") el.focus();
            });
            return;
          }
          if (req.action === "embed_chat_image_metadata") {
            const key = req.storageKey || "";
            const apiKey = typeof req.apiKey === "string" ? req.apiKey : "";
            const entry = originalChatPhotos.get(key);
            if (!entry) {
              emitBatchEvent({
                type: "error",
                message: "Original image is no longer in browser memory (page was reloaded)."
              });
              return;
            }
            try {
              const fd = new FormData();
              fd.append("file", entry.file, entry.name);
              fd.append("description", String(req.description || ""));
              const resp = await fetchWithHarnessAuth(
                "/v1/tools/embed-image-metadata",
                { method: "POST", body: fd },
                apiKey
              );
              if (!resp.ok) {
                const errData = await resp.json().catch(() => null);
                const msg = (errData && errData.error && errData.error.message) || ("HTTP " + resp.status);
                throw new Error(msg);
              }
              const blob = await resp.blob();
              const dlName = parseContentDispositionFilename(resp.headers.get("content-disposition"), entry.name);
              triggerBlobDownload(blob, dlName);
              emitBatchEvent({ type: "export_done", filename: dlName });
            } catch (err) {
              logErr("chat image metadata embed failed", err);
              emitBatchEvent({
                type: "error",
                message: (err && err.message) ? err.message : String(err)
              });
            }
            return;
          }
        });
      }

      if (app.ports.removeBinaryFile) {
        app.ports.removeBinaryFile.subscribe((fname) => {
          binaryAttachments.delete(fname);
          parsedDocuments.delete(fname);
        });
      }

      if (app.ports.saveState) {
        app.ports.saveState.subscribe((state) => {
          let stateToPersist = state;
          if (state && state.settings) {
            const key = typeof state.settings.apiKey === "string" ? state.settings.apiKey : "";
            currentApiKey = key;
            try {
              if (key.trim()) {
                sessionStorage.setItem(SESSION_API_KEY_STORAGE, key);
              } else {
                sessionStorage.removeItem(SESSION_API_KEY_STORAGE);
              }
            } catch (_) {}
            if (state.settings.rememberApiKey !== true && key) {
              stateToPersist = {
                ...state,
                settings: { ...state.settings, apiKey: "" }
              };
            }
            applyTheme(state.settings.theme);
            applyLanguage(state.settings.language);
          }
          try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(stateToPersist));
            localStorage.removeItem("rkllm_pwa_state_v1");
          } catch (err) {
            warn("localStorage save failed (quota?), stripping inline images for fallback", err);
            try {
              const slim = {
                ...stateToPersist,
                conversations: Array.isArray(stateToPersist.conversations)
                  ? stateToPersist.conversations.map((c) => ({
                      ...c,
                      messages: Array.isArray(c.messages)
                        ? c.messages.map((m) => ({ ...m, images: [] }))
                        : []
                    }))
                  : []
              };
              localStorage.setItem(STORAGE_KEY, JSON.stringify(slim));
              localStorage.removeItem("rkllm_pwa_state_v1");
            } catch (_) {}
          }
          idbPersistAppState(stateToPersist);
        });
      }

      // Multi-tab BroadcastChannel & Web Locks (IDB opened during boot above)
      const TAB_ID = Math.random().toString(36).slice(2, 10);
      const syncChannel = typeof BroadcastChannel !== "undefined"
        ? new BroadcastChannel("rkllm-sync")
        : null;

      async function idbPersistAppState(state) {
        const db = await openWebuiDb();
        if (!db || !state) return;
        try {
          const tx = db.transaction(["kv", "threads", "messages", "outbox", "blobs"], "readwrite");
          tx.objectStore("kv").put(state, "state");
          const threadStore = tx.objectStore("threads");
          const msgStore = tx.objectStore("messages");
          const outboxStore = tx.objectStore("outbox");
          const blobStore = tx.objectStore("blobs");
          threadStore.clear();
          msgStore.clear();
          outboxStore.clear();
          blobStore.clear();
          const convs = Array.isArray(state.conversations) ? state.conversations : [];
          for (const c of convs) {
            threadStore.put({
              id: c.id,
              title: c.title || "",
              model: (state.settings && state.settings.selectedModel) || "",
              updated_at: c.updatedAt || Date.now()
            });
            for (const m of (Array.isArray(c.messages) ? c.messages : [])) {
              const imgs = Array.isArray(m.images) ? m.images : [];
              imgs.forEach((imgUrl, idx) => {
                if (typeof imgUrl === "string" && imgUrl.startsWith("data:")) {
                  blobStore.put({
                    id: `${c.id}:${m.id}:${idx}`,
                    mime_type: "image/jpeg",
                    blob: imgUrl
                  });
                }
              });
              msgStore.put({
                id: `${c.id}:${m.id}`,
                thread_id: c.id,
                role: m.role || "user",
                content: m.content || "",
                reasoning: m.reasoning || "",
                status: m.pendingJob ? m.pendingJob.status : "done",
                job_id: m.pendingJob ? m.pendingJob.jobId : null,
                created_at: m.createdAt || Date.now()
              });
            }
            for (const qp of (Array.isArray(c.queuedPrompts) ? c.queuedPrompts : [])) {
              outboxStore.put({
                idempotency_key: qp.id || `${c.id}:${Date.now()}`,
                thread_id: c.id,
                message_id: qp.id || "",
                payload: qp.text || "",
                image_blob_ids: [],
                model: (state.settings && state.settings.selectedModel) || "",
                status: "queued",
                retry_count: 0,
                next_retry_at: Date.now(),
                created_at: qp.createdAt || Date.now()
              });
            }
          }
          if (syncChannel) {
            syncChannel.postMessage({ type: "state_updated", tabId: TAB_ID });
          }
        } catch (err) {
          warn("IndexedDB persist failed", err);
        }
      }

      function emitJobEvent(ev) {
        if (app.ports.onJobEvent) {
          app.ports.onJobEvent.send(ev);
        }
        if (syncChannel) {
          try {
            syncChannel.postMessage({ type: "job_event", tabId: TAB_ID, event: ev });
          } catch (_) {}
        }
      }

      async function withOutboxDrainLock(fn) {
        if (navigator.locks && typeof navigator.locks.request === "function") {
          return navigator.locks.request("rkllm-outbox-drain", { ifAvailable: true }, async (lock) => {
            if (!lock) {
              log("outbox drain lock held by another tab; skipping duplicate submit");
              return { skipped: true };
            }
            return fn();
          });
        }
        return fn();
      }

      function registerBackgroundSync() {
        if ("serviceWorker" in navigator && "SyncManager" in window) {
          navigator.serviceWorker.ready
            .then((reg) => reg.sync && reg.sync.register("rkllm-outbox"))
            .catch(() => {});
        }
      }

      if (syncChannel) {
        syncChannel.onmessage = async (msg) => {
          const d = msg && msg.data;
          if (!d || d.tabId === TAB_ID) return;
          if (d.type === "job_event" && d.event && d.event.convId) {
            if (!activeJobStreams.has(d.event.convId) && app.ports.onJobEvent) {
              app.ports.onJobEvent.send(d.event);
            }
            return;
          }
          if (d.type === "state_updated" && app.ports.onExternalStateSync) {
            const synced = await idbLoadAppState();
            if (synced) {
              app.ports.onExternalStateSync.send(synced);
            }
          }
        };
      }

      if (app.ports.copyText) {
        app.ports.copyText.subscribe((text) => {
          triggerHaptic(8);
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).catch(() => {});
          }
        });
      }

      function emitClockTick() {
        if (app.ports.onClockTick) {
          app.ports.onClockTick.send({
            nowMs: Date.now(),
            todayStartMs: getTodayStartMs()
          });
        }
      }

      let thinkingTickTimer = null;
      if (app.ports.setThinkingTimer) {
        app.ports.setThinkingTimer.subscribe((active) => {
          if (active) {
            if (!thinkingTickTimer) {
              emitClockTick();
              thinkingTickTimer = setInterval(emitClockTick, 500);
            }
          } else if (thinkingTickTimer) {
            clearInterval(thinkingTickTimer);
            thinkingTickTimer = null;
          }
        });
      }

      setInterval(() => {
        if (document.visibilityState === "visible") {
          emitClockTick();
        }
      }, 60000);

      let toastDismissTimer = null;
      if (app.ports.scheduleToastDismiss) {
        app.ports.scheduleToastDismiss.subscribe((toastId) => {
          if (toastDismissTimer) {
            clearTimeout(toastDismissTimer);
            toastDismissTimer = null;
          }
          toastDismissTimer = setTimeout(() => {
            toastDismissTimer = null;
            if (app.ports.onToastExpired) {
              app.ports.onToastExpired.send(toastId);
            }
          }, 2400);
        });
      }

      if (app.ports.downloadContent) {
        app.ports.downloadContent.subscribe((req) => {
          if (!req || typeof req.content !== "string") return;
          const filename = (typeof req.filename === "string" && req.filename.trim()) ? req.filename.trim() : "output.txt";
          const mime = (typeof req.mime === "string" && req.mime.trim()) ? req.mime.trim() : "text/plain;charset=utf-8";
          const blob = new Blob([req.content], { type: mime });
          triggerBlobDownload(blob, filename);
        });
      }

      function slugifyTitle(title) {
        const s = String(title || "chat")
          .normalize("NFKD")
          .replace(/[\u0300-\u036f]/g, "")
          .toLowerCase()
          .replace(/[^a-z0-9]+/g, "-")
          .replace(/^-+|-+$/g, "")
          .slice(0, 40);
        return s || "chat";
      }

      function formatFence(text, lang) {
        const body = String(text || "");
        const fence = body.includes("```") ? "````" : "```";
        return fence + (lang || "") + "\n" + body + "\n" + fence;
      }

      function formatTranscriptMarkdown(payload, exportedAt) {
        const conv = payload.conversation || {};
        const s = payload.settings || {};
        const h = payload.health || null;
        const L = payload.labels || {};
        const files = Array.isArray(payload.attachedFiles) ? payload.attachedFiles : [];
        const msgs = Array.isArray(conv.messages) ? conv.messages : [];
        const lines = [];

        lines.push("# " + (L.titlePrefix || "RKLLM Chat Transcript") + ": " + (conv.title || L.untitled || "Untitled"));
        lines.push("");
        lines.push("- **" + (L.exported || "Exported") + ":** " + exportedAt);
        lines.push("- **" + (L.conversationId || "Conversation ID") + ":** `" + (conv.id || "") + "`");
        if (h && h.model) {
          lines.push(
            "- **" + (L.server || "Server") + ":** `" + h.model + "` · " + (L.template || "template") + " `" + (h.chatTemplate || "") +
            "` · max_context_len `" + (h.maxContextLen || "") + "`" +
            (h.checkpoint ? " · checkpoint" : "")
          );
          const caps = [];
          if (h.webFetch) caps.push(h.webFetchBrowser ? "web_fetch(browser)" : "web_fetch");
          if (h.webSearch) caps.push("web_search(" + (h.webSearchBackend || "ddg") + ")");
          if (h.pyodide) caps.push("pyodide");
          if (h.docs) caps.push("docs");
          if (h.vision) caps.push("vision");
          lines.push("- **" + (L.capabilities || "Server Capabilities") + ":** " + (caps.join(", ") || (L.none || "(none)")));
        }
        const enabledTools = [];
        if (s.enableWebFetch) {
          const approveLabel = s.confirmWebFetch ? (L.confirm || "confirm") : (L.auto || "auto");
          const webTools = (h && h.webFetchBrowser) ? "web_fetch, web_browse" : "web_fetch";
          enabledTools.push(webTools + " (" + approveLabel + ")");
        }
        if (s.enablePySandbox) enabledTools.push("run_python", "create_pdf");
        lines.push(
          "- **" + (L.settings || "Settings") + ":** thinking=" + Boolean(s.enableThinking) +
          (s.thinkingBudget ? ", thinking_budget=" + s.thinkingBudget : "") +
          ", temp=" + (s.temperature || L.defaultVal || "default") +
          ", max_tokens=" + (s.maxTokens || L.auto || "auto") +
          (s.promptLanguage ? ", prompt_language=" + s.promptLanguage : "") +
          (payload.currentDateLabel ? ", date=" + payload.currentDateLabel : "") +
          ", tools=[" + enabledTools.join(", ") + "]"
        );
        if (payload.errorBanner) {
          lines.push("- **" + (L.errorBanner || "Active Error Banner") + ":** " + payload.errorBanner);
        }
        lines.push("");

        if (s.systemPrompt && s.systemPrompt.trim()) {
          lines.push("## " + (L.systemPrompt || "System Prompt"));
          lines.push("");
          lines.push(formatFence(s.systemPrompt.trim(), "text"));
          lines.push("");
        }

        if (files.length > 0) {
          lines.push("## " + (L.attachedFiles || "Attached Local Files"));
          lines.push("");
          for (const f of files) {
            lines.push(
              "- `" + f.name + "` (" + (f.kind || "text") + ", " + (f.size || 0) + " " + (L.bytes || "bytes") +
              (f.summary ? ", " + f.summary : "") + ")"
            );
          }
          lines.push("");
        }

        lines.push("## " + (L.messages || "Messages") + " (" + msgs.length + ")");
        lines.push("");

        msgs.forEach((m, idx) => {
          const num = idx + 1;
          if (m.role === "user") {
            lines.push("### " + num + ". " + (L.user || "User"));
            lines.push("");
            if (m.imageCount > 0) {
              lines.push("_[" + m.imageCount + " " + (L.photosAttached || "photo(s) attached") + "]_");
              lines.push("");
            }
            lines.push(m.content || "");
            lines.push("");
            return;
          }
          if (m.role === "tool") {
            const status = m.toolOk ? (L.toolOk || "ok") : (L.toolError || "error");
            const metaBits = [status];
            if (m.toolRenderedWith) metaBits.push(m.toolRenderedWith);
            if (m.toolElapsedMs > 0) metaBits.push((m.toolElapsedMs / 1000).toFixed(1) + "s");
            if (m.toolCallId) metaBits.push("id=`" + m.toolCallId + "`");
            lines.push(
              "### " + num + ". " + (L.tool || "Tool") + " · `" + (m.toolName || "tool") + "` (" + metaBits.join(", ") + ")"
            );
            lines.push("");
            if (m.imageCount > 0) {
              lines.push("_[" + m.imageCount + " " + (L.chartsRendered || "rendered chart image(s)") + "]_");
              lines.push("");
            }
            lines.push(formatFence(m.content || "(empty)", "text"));
            lines.push("");
            return;
          }

          const modelSuffix = m.model ? " (`" + m.model + "`)" : "";
          lines.push("### " + num + ". " + (L.assistant || "Assistant") + modelSuffix);
          lines.push("");
          if (m.reasoning && m.reasoning.trim()) {
            lines.push("<details>");
            lines.push("<summary>" + (L.reasoning || "Reasoning") + "</summary>");
            lines.push("");
            lines.push(formatFence(m.reasoning.trim(), "text"));
            lines.push("");
            lines.push("</details>");
            lines.push("");
          }
          if (m.content && m.content.trim()) {
            lines.push(m.content);
            lines.push("");
          }
          if (Array.isArray(m.toolCalls) && m.toolCalls.length > 0) {
            for (const tc of m.toolCalls) {
              lines.push("**" + (L.toolCall || "Tool Call") + ":** `" + tc.name + "` (`" + tc.id + "`)");
              lines.push("");
              let prettyArgs = tc.arguments || "{}";
              try {
                prettyArgs = JSON.stringify(JSON.parse(prettyArgs), null, 2);
              } catch (_) {}
              lines.push(formatFence(prettyArgs, "json"));
              lines.push("");
            }
          }
          if (m.stats) {
            const secs = (m.stats.elapsedMs || 0) / 1000;
            const decodeSecs = (m.stats.decodeMs || 0) > 0 ? (m.stats.decodeMs / 1000) : secs;
            const tps = decodeSecs > 0 && m.stats.completionTokens > 0
              ? " · " + (m.stats.completionTokens / decodeSecs).toFixed(1) + " tok/s"
              : "";
            const cachedPart = (m.stats.cachedTokens || 0) > 0
              ? " (" + m.stats.cachedTokens + " " + (L.cached || "cached") + ")"
              : "";
            const extraParts = [];
            if ((m.stats.prefillMs || 0) > 0) {
              extraParts.push((L.prefill || "prefill") + " " + (m.stats.prefillMs / 1000).toFixed(1) + "s");
            }
            if ((m.stats.queueMs || 0) > 0) {
              extraParts.push((L.queue || "queue") + " " + (m.stats.queueMs / 1000).toFixed(1) + "s");
            }
            if (m.cancelled) {
              extraParts.push(L.stopped || "Stopped");
            }
            const extraSuffix = extraParts.length > 0 ? " · " + extraParts.join(" · ") : "";
            lines.push(
              "_" + (L.stats || "Stats") + ": " + (m.stats.promptTokens || 0) + " " + (L.prompt || "prompt") + cachedPart + " · " +
              (m.stats.completionTokens || 0) + " " + (L.gen || "gen") + " · " +
              secs.toFixed(2) + "s" + tps + extraSuffix + "_"
            );
            lines.push("");
          } else if (m.cancelled) {
            lines.push("_[" + (L.stopped || "Stopped") + "]_");
            lines.push("");
          }
        });

        if (eventLog.length > 0) {
          lines.push("## " + (L.clientLog || "Client Event Log") + " (" + eventLog.length + ")");
          lines.push("");
          const logLines = eventLog.map((ev) => {
            const parts = ev.data.map((d) => typeof d === "string" ? d : JSON.stringify(d));
            return ev.ts + " [" + ev.level + "] " + parts.join(" ");
          });
          lines.push(formatFence(logLines.join("\n"), "text"));
          lines.push("");
        }

        return lines.join("\n");
      }

      if (app.ports.downloadTranscript) {
        app.ports.downloadTranscript.subscribe((payload) => {
          try {
            const exportedAt = new Date().toISOString();
            const stamp = exportedAt.replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z").replace("T", "-");
            const slug = slugifyTitle(payload && payload.conversation && payload.conversation.title);
            const isJson = payload && payload.format === "json";
            const ext = isJson ? "json" : "md";
            const filename = "rkllm-transcript-" + slug + "-" + stamp + "." + ext;
            const content = isJson
              ? JSON.stringify({ exportedAt, ...payload, eventLog }, null, 2)
              : formatTranscriptMarkdown(payload || {}, exportedAt);
            const mime = isJson ? "application/json;charset=utf-8" : "text/markdown;charset=utf-8";
            const blob = new Blob([content], { type: mime });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            log("transcript exported", { filename, format: ext, chars: content.length });
          } catch (err) {
            logErr("transcript export failed", err);
          }
        });
      }

      // --- Chat auto-follow scroll state ---
      // Only auto-scroll #messages-scroll during streaming while the user is
      // following the bottom. Any upward scroll gesture pauses auto-follow
      // until the user scrolls back to the bottom or triggers an explicit
      // navigation/submit (force === true).
      const CHAT_SCROLL_REENGAGE_PX = 24;
      const CHAT_SCROLL_UPWARD_COOLDOWN_MS = 250;
      let chatAutoFollow = true;
      let lastMessagesScrollTop = 0;
      let lastUpwardScrollIntentAt = 0;
      let isTouchingMessages = false;
      let touchMessagesStartY = null;
      let touchMessagesLastY = null;
      let touchDragDir = null;
      let isDraggingMessagesScrollbar = false;
      let pendingScrollRaf = null;
      let pendingScrollForce = false;
      let scrollBottomBtnVisible = false;
      let smoothScrollingUntil = 0;

      function getMessagesScrollEl() {
        return document.getElementById("messages-scroll");
      }

      function getDistanceFromBottom(el) {
        return Math.max(0, el.scrollHeight - el.scrollTop - el.clientHeight);
      }

      function hasScrollableOverflow(el) {
        return Boolean(el) && el.scrollHeight > el.clientHeight + 2;
      }

      function updateScrollBottomVisibility() {
        const el = getMessagesScrollEl();
        let next = false;
        if (el && hasScrollableOverflow(el)) {
          const dist = getDistanceFromBottom(el);
          if (dist <= 48) {
            smoothScrollingUntil = 0;
          }
          if (performance.now() < smoothScrollingUntil && chatAutoFollow) {
            next = false;
          } else {
            next = scrollBottomBtnVisible ? dist > 48 : dist > 120;
          }
        }
        if (next !== scrollBottomBtnVisible) {
          scrollBottomBtnVisible = next;
          if (app.ports.onScrollBottomVisibility) {
            app.ports.onScrollBottomVisibility.send(next);
          }
        }
      }

      function hasScrollableAncestorAbove(target, stopEl) {
        let node = target instanceof Element ? target : null;
        while (node && node !== stopEl) {
          if (node.scrollTop > 0) {
            const oy = window.getComputedStyle(node).overflowY;
            if (oy === "auto" || oy === "scroll" || oy === "overlay") {
              return true;
            }
          }
          node = node.parentElement;
        }
        return false;
      }

      function pauseChatAutoFollow() {
        chatAutoFollow = false;
        smoothScrollingUntil = 0;
        lastUpwardScrollIntentAt = performance.now();
      }

      function isEventOnVerticalScrollbar(ev, el) {
        if (!el || ev.target !== el) return false;
        const rect = el.getBoundingClientRect();
        return ev.clientX >= rect.left + el.clientWidth || ev.clientX < rect.left + el.clientLeft;
      }

      function resetEmptyComposerHeight() {
        const ta = document.getElementById("composer-input");
        if (ta && !ta.value && ta.style.height) {
          ta.style.height = "";
        }
      }

      document.addEventListener("wheel", (ev) => {
        const el = getMessagesScrollEl();
        if (!el || !el.contains(ev.target)) return;
        if (ev.ctrlKey) return;
        if (ev.deltaY < 0) {
          if (hasScrollableOverflow(el) && !hasScrollableAncestorAbove(ev.target, el)) {
            pauseChatAutoFollow();
          }
        } else if (ev.deltaY > 0 && !chatAutoFollow) {
          if (getDistanceFromBottom(el) <= CHAT_SCROLL_REENGAGE_PX) {
            chatAutoFollow = true;
          }
        }
      }, { passive: true, capture: true });

      document.addEventListener("touchstart", (ev) => {
        const el = getMessagesScrollEl();
        if (!el || !el.contains(ev.target) || !ev.touches || ev.touches.length !== 1) return;
        isTouchingMessages = true;
        touchMessagesStartY = ev.touches[0].clientY;
        touchMessagesLastY = touchMessagesStartY;
        touchDragDir = null;
      }, { passive: true, capture: true });

      document.addEventListener("touchmove", (ev) => {
        if (!isTouchingMessages || touchMessagesLastY === null || !ev.touches || ev.touches.length !== 1) return;
        if (activeDrawerSwipe && activeDrawerSwipe.locked === "horizontal") return;
        const el = getMessagesScrollEl();
        if (!el) return;
        const y = ev.touches[0].clientY;
        if (
          touchMessagesStartY !== null &&
          y - touchMessagesStartY > 18 &&
          document.activeElement &&
          document.activeElement.id === "composer-input"
        ) {
          document.activeElement.blur();
        }
        const dy = y - touchMessagesLastY;
        if (dy > 3) {
          touchDragDir = "up-chat";
          touchMessagesLastY = y;
          if (hasScrollableOverflow(el) && !hasScrollableAncestorAbove(ev.target, el)) {
            pauseChatAutoFollow();
          }
        } else if (dy < -3) {
          touchDragDir = "down-chat";
          touchMessagesLastY = y;
        }
      }, { passive: true, capture: true });

      function endTouchMessages() {
        const dir = touchDragDir;
        isTouchingMessages = false;
        touchMessagesStartY = null;
        touchMessagesLastY = null;
        touchDragDir = null;
        if (dir === "down-chat" && !chatAutoFollow) {
          const el = getMessagesScrollEl();
          if (el && getDistanceFromBottom(el) <= CHAT_SCROLL_REENGAGE_PX) {
            chatAutoFollow = true;
          }
        }
      }
      document.addEventListener("touchend", endTouchMessages, { passive: true, capture: true });
      document.addEventListener("touchcancel", endTouchMessages, { passive: true, capture: true });

      document.addEventListener("pointerdown", (ev) => {
        const el = getMessagesScrollEl();
        if (el && isEventOnVerticalScrollbar(ev, el)) {
          isDraggingMessagesScrollbar = true;
        }
      }, true);

      function endScrollbarDrag() {
        if (!isDraggingMessagesScrollbar) return;
        isDraggingMessagesScrollbar = false;
        if (!chatAutoFollow) {
          const el = getMessagesScrollEl();
          if (
            el &&
            getDistanceFromBottom(el) <= CHAT_SCROLL_REENGAGE_PX &&
            performance.now() - lastUpwardScrollIntentAt > CHAT_SCROLL_UPWARD_COOLDOWN_MS
          ) {
            chatAutoFollow = true;
          }
        }
      }
      window.addEventListener("pointerup", endScrollbarDrag, true);
      window.addEventListener("pointercancel", endScrollbarDrag, true);
      window.addEventListener("blur", endScrollbarDrag);

      document.addEventListener("keydown", (ev) => {
        const target = ev.target;
        if (
          target instanceof Element &&
          target.closest("input, textarea, select, [contenteditable='true'], [contenteditable='']")
        ) {
          return;
        }
        const el = getMessagesScrollEl();
        if (!el || !hasScrollableOverflow(el)) return;
        if (
          ev.key === "PageUp" ||
          ev.key === "ArrowUp" ||
          ev.key === "Home" ||
          (ev.key === " " && ev.shiftKey)
        ) {
          pauseChatAutoFollow();
        }
      }, true);

      document.addEventListener("scroll", (ev) => {
        const el = ev.target;
        if (!el || el.id !== "messages-scroll") return;
        const currentTop = el.scrollTop;
        const distFromBottom = getDistanceFromBottom(el);
        const now = performance.now();
        if (currentTop < lastMessagesScrollTop - 1 && distFromBottom > 4) {
          chatAutoFollow = false;
          lastUpwardScrollIntentAt = now;
        } else if (
          !chatAutoFollow &&
          !isTouchingMessages &&
          !isDraggingMessagesScrollbar &&
          currentTop >= lastMessagesScrollTop &&
          distFromBottom <= CHAT_SCROLL_REENGAGE_PX &&
          now - lastUpwardScrollIntentAt > CHAT_SCROLL_UPWARD_COOLDOWN_MS
        ) {
          chatAutoFollow = true;
        }
        lastMessagesScrollTop = currentTop;
        updateScrollBottomVisibility();
      }, true);

      if (app.ports.scrollBottom) {
        app.ports.scrollBottom.subscribe((force) => {
          const isForce = Boolean(force);
          if (isForce) {
            chatAutoFollow = true;
            pendingScrollForce = true;
          } else if (!chatAutoFollow) {
            resetEmptyComposerHeight();
            updateScrollBottomVisibility();
            return;
          }
          if (pendingScrollRaf !== null) return;
          pendingScrollRaf = requestAnimationFrame(() => {
            const shouldForce = pendingScrollForce;
            pendingScrollRaf = null;
            pendingScrollForce = false;
            if (shouldForce) {
              autoResizeComposer();
            } else {
              resetEmptyComposerHeight();
            }
            if (!shouldForce && (!chatAutoFollow || isTouchingMessages || isDraggingMessagesScrollbar)) {
              updateScrollBottomVisibility();
              return;
            }
            const el = getMessagesScrollEl();
            if (el) {
              el.scrollTop = el.scrollHeight;
              lastMessagesScrollTop = el.scrollTop;
            }
            const thinkingBox = document.querySelector(".thinking-box.is-thinking .thinking-content");
            if (thinkingBox && thinkingBox.scrollHeight - thinkingBox.scrollTop - thinkingBox.clientHeight <= 60) {
              thinkingBox.scrollTop = thinkingBox.scrollHeight;
            }
            updateScrollBottomVisibility();
          });
        });
      }

      if (app.ports.smoothScrollBottom) {
        app.ports.smoothScrollBottom.subscribe(() => {
          chatAutoFollow = true;
          if (scrollBottomBtnVisible) {
            scrollBottomBtnVisible = false;
            if (app.ports.onScrollBottomVisibility) {
              app.ports.onScrollBottomVisibility.send(false);
            }
          }
          const el = getMessagesScrollEl();
          if (el) {
            const reduced =
              window.matchMedia &&
              window.matchMedia("(prefers-reduced-motion: reduce)").matches;
            smoothScrollingUntil = reduced ? 0 : performance.now() + 900;
            el.scrollTo({
              top: el.scrollHeight,
              behavior: reduced ? "auto" : "smooth"
            });
            lastMessagesScrollTop = el.scrollTop;
          }
        });
      }

      let vvRaf = null;
      function syncVisualViewport() {
        const vv = window.visualViewport;
        if (!vv) {
          updateScrollBottomVisibility();
          return;
        }
        const vvHeight = Math.round(vv.height);
        const keyboardDelta = window.innerHeight - vv.height;
        const root = document.documentElement;
        if (keyboardDelta > 120) {
          root.style.setProperty("--app-height", vvHeight + "px");
          root.classList.add("keyboard-open");
          if (vv.offsetTop > 0) {
            window.scrollTo(0, 0);
          }
          if (chatAutoFollow) {
            const el = getMessagesScrollEl();
            if (el) {
              el.scrollTop = el.scrollHeight;
              lastMessagesScrollTop = el.scrollTop;
            }
          }
        } else if (keyboardDelta <= 60) {
          root.classList.remove("keyboard-open");
          root.style.removeProperty("--app-height");
        }
        updateScrollBottomVisibility();
      }
      function scheduleVisualViewportSync() {
        if (vvRaf !== null) return;
        vvRaf = requestAnimationFrame(() => {
          vvRaf = null;
          syncVisualViewport();
        });
      }
      if (window.visualViewport) {
        window.visualViewport.addEventListener("resize", scheduleVisualViewportSync);
        window.visualViewport.addEventListener("scroll", scheduleVisualViewportSync);
      }
      window.addEventListener("orientationchange", scheduleVisualViewportSync);
      window.addEventListener("resize", scheduleVisualViewportSync);

      if (app.ports.abortStream) {
        app.ports.abortStream.subscribe(() => {
          triggerHaptic(12);
          if (activeController) {
            activeController.abort();
            activeController = null;
          }
        });
      }

      let activeCompressController = null;
      let activeBookmarkExtractController = null;

      function normalizeExtractedBookmark(bmObj, fallbackUrl) {
        const obj = (bmObj && typeof bmObj === "object" && !Array.isArray(bmObj)) ? bmObj : {};
        const url = (typeof obj.url === "string" && obj.url.trim())
          ? obj.url.trim()
          : (typeof fallbackUrl === "string" ? fallbackUrl.trim() : "");
        const title = typeof obj.title === "string" ? obj.title.trim() : "";
        const description = typeof obj.description === "string" ? obj.description.trim() : "";
        let tags = [];
        if (Array.isArray(obj.tags)) {
          tags = obj.tags.map((t) => String(t || "").trim()).filter(Boolean).slice(0, 12);
        } else if (typeof obj.tags === "string") {
          tags = obj.tags.split(/[,;\n]+/).map((t) => t.trim()).filter(Boolean).slice(0, 12);
        }
        return { url, title, description, tags };
      }

      function parseShortcutCompressionOutput(rawText, fallbackReq, fallbackBookmarkUrl) {
        let cleaned = typeof rawText === "string" ? rawText : "";
        cleaned = cleaned
          .replace(/<think>[\s\S]*?<\/think>/gi, "")
          .replace(/<\|thought\|>[\s\S]*?(?:<\|\/thought\|>|$)/gi, "")
          .trim();

        const candidates = [];
        const fenceMatch = cleaned.match(/```(?:json)?\s*([\s\S]*?)```/i);
        if (fenceMatch && fenceMatch[1]) {
          candidates.push(fenceMatch[1].trim());
        }
        candidates.push(cleaned);
        const firstBrace = cleaned.indexOf("{");
        const lastBrace = cleaned.lastIndexOf("}");
        if (firstBrace >= 0 && lastBrace > firstBrace) {
          candidates.push(cleaned.slice(firstBrace, lastBrace + 1));
        }

        const normalizeReq = (val) => {
          if (typeof val !== "string") return null;
          const v = val.trim().toLowerCase();
          if (v === "none") return "none";
          if (v === "text" || v === "input") return "text";
          if (v === "attachment" || v === "file") return "attachment";
          if (v === "image" || v === "photo") return "image";
          return null;
        };

        for (const cand of candidates) {
          try {
            const parsed = JSON.parse(cand);
            if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
              const title = typeof parsed.title === "string" ? parsed.title.trim() : "";
              const prompt = typeof parsed.prompt === "string" ? parsed.prompt.trim() : "";
              const req = normalizeReq(parsed.requirement) || fallbackReq || "none";
              const bm = normalizeExtractedBookmark(parsed.bookmark, fallbackBookmarkUrl);
              if (prompt) {
                return {
                  ok: true,
                  title,
                  prompt,
                  requirement: req,
                  bookmarkUrl: bm.url,
                  bookmarkTitle: bm.title,
                  bookmarkDescription: bm.description,
                  bookmarkTags: bm.tags,
                  error: null
                };
              }
            }
          } catch (_) {}
        }

        const fallbackBm = normalizeExtractedBookmark(null, fallbackBookmarkUrl);
        if (cleaned) {
          return {
            ok: true,
            title: "",
            prompt: cleaned.replace(/^```[a-z]*\s*/i, "").replace(/```$/, "").trim(),
            requirement: fallbackReq || "none",
            bookmarkUrl: fallbackBm.url,
            bookmarkTitle: fallbackBm.title,
            bookmarkDescription: fallbackBm.description,
            bookmarkTags: fallbackBm.tags,
            error: null
          };
        }
        return {
          ok: false,
          title: "",
          prompt: "",
          requirement: fallbackReq || "none",
          bookmarkUrl: fallbackBm.url,
          bookmarkTitle: "",
          bookmarkDescription: "",
          bookmarkTags: [],
          error: "Empty response from model"
        };
      }

      function parseBookmarkExtractionOutput(rawText, fallbackUrl) {
        let cleaned = typeof rawText === "string" ? rawText : "";
        cleaned = cleaned
          .replace(/<think>[\s\S]*?<\/think>/gi, "")
          .replace(/<\|thought\|>[\s\S]*?(?:<\|\/thought\|>|$)/gi, "")
          .trim();

        const candidates = [];
        const fenceMatch = cleaned.match(/```(?:json)?\s*([\s\S]*?)```/i);
        if (fenceMatch && fenceMatch[1]) {
          candidates.push(fenceMatch[1].trim());
        }
        candidates.push(cleaned);
        const firstBrace = cleaned.indexOf("{");
        const lastBrace = cleaned.lastIndexOf("}");
        if (firstBrace >= 0 && lastBrace > firstBrace) {
          candidates.push(cleaned.slice(firstBrace, lastBrace + 1));
        }

        for (const cand of candidates) {
          try {
            const parsed = JSON.parse(cand);
            if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
              const bm = normalizeExtractedBookmark(parsed, fallbackUrl);
              if (bm.url || bm.title) {
                return { ok: true, ...bm, error: null };
              }
            }
          } catch (_) {}
        }
        const fb = normalizeExtractedBookmark(null, fallbackUrl);
        return { ok: false, ...fb, error: "Could not parse bookmark JSON from model output" };
      }

      if (app.ports.abortCompressShortcut) {
        app.ports.abortCompressShortcut.subscribe(() => {
          if (activeCompressController) {
            activeCompressController.abort();
            activeCompressController = null;
          }
        });
      }

      if (app.ports.abortExtractBookmark) {
        app.ports.abortExtractBookmark.subscribe(() => {
          if (activeBookmarkExtractController) {
            activeBookmarkExtractController.abort();
            activeBookmarkExtractController = null;
          }
        });
      }

      if (app.ports.extractBookmark) {
        app.ports.extractBookmark.subscribe(async (req) => {
          if (activeBookmarkExtractController) {
            activeBookmarkExtractController.abort();
          }
          const controller = new AbortController();
          activeBookmarkExtractController = controller;
          const fallbackUrl = (req && typeof req.detectedUrl === "string") ? req.detectedUrl.trim() : "";
          const langHint = (req && typeof req.languageHint === "string" && req.languageHint) ? req.languageHint : "match the chat language";
          const sysPrompt =
            "You identify the main public web service/website used in a chat conversation so it can be saved as a shared server bookmark for future web_search prioritization.\n" +
            "Return ONLY a JSON object with keys: url, title, description, tags.\n" +
            "- url: the main public https:// service entry URL (prefer the clean service/search page URL rather than an ephemeral session link; heuristic candidate: \"" + fallbackUrl + "\").\n" +
            "- title: concise 2-5 word service name (e.g. \"VR Train Timetables\" or \"HSL Journey Planner\").\n" +
            "- description: 1-2 sentence description of what tasks/queries this service answers so web_search can match future requests.\n" +
            "- tags: array of 3-8 short lowercase search keywords (include both service name and key topic terms).\n" +
            "- Language: " + langHint + ".\n" +
            "Output strictly valid JSON with no extra prose.";

          const headers = { "Content-Type": "application/json" };
          const apiKey = (req && typeof req.apiKey === "string") ? req.apiKey.trim() : "";
          if (apiKey) {
            headers["Authorization"] = "Bearer " + apiKey;
          }

          try {
            const resp = await fetch("/v1/chat/completions", {
              method: "POST",
              headers,
              signal: controller.signal,
              body: JSON.stringify({
                model: (req && req.model) || "rkllm",
                stream: false,
                temperature: 0.2,
                max_tokens: 384,
                enable_thinking: false,
                chat_template_kwargs: { enable_thinking: false },
                messages: [
                  { role: "system", content: sysPrompt },
                  { role: "user", content: (req && req.transcript) || "" }
                ]
              })
            });
            if (!resp.ok) {
              const errBody = await resp.text().catch(() => "");
              throw new Error("HTTP " + resp.status + (errBody ? ": " + errBody.slice(0, 160) : ""));
            }
            const data = await resp.json();
            const content =
              (data && data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content) ||
              "";
            const result = parseBookmarkExtractionOutput(content, fallbackUrl);
            if (activeBookmarkExtractController === controller) {
              activeBookmarkExtractController = null;
              if (app.ports.onBookmarkExtracted) {
                app.ports.onBookmarkExtracted.send(result);
              }
            }
          } catch (err) {
            if (activeBookmarkExtractController === controller) {
              activeBookmarkExtractController = null;
            }
            if (err && err.name === "AbortError") {
              return;
            }
            warn("bookmark extraction failed", err);
            if (app.ports.onBookmarkExtracted) {
              app.ports.onBookmarkExtracted.send({
                ok: false,
                url: fallbackUrl,
                title: "",
                description: "",
                tags: [],
                error: err && err.message ? String(err.message) : "Request failed"
              });
            }
          }
        });
      }

      if (app.ports.compressShortcut) {
        app.ports.compressShortcut.subscribe(async (req) => {
          if (activeCompressController) {
            activeCompressController.abort();
          }
          const controller = new AbortController();
          activeCompressController = controller;
          const fallbackReq = (req && typeof req.detectedRequirement === "string") ? req.detectedRequirement : "none";
          const fallbackBookmarkUrl = (req && typeof req.detectedServiceUrl === "string") ? req.detectedServiceUrl.trim() : "";
          const langHint = (req && typeof req.languageHint === "string" && req.languageHint) ? req.languageHint : "match the chat language";
          const sysPrompt =
            "You compress a completed chat conversation into a single reusable prompt shortcut.\n" +
            "Return ONLY a JSON object with keys: title, prompt, requirement, bookmark.\n" +
            "- title: concise 2-5 word label.\n" +
            "- prompt: self-contained, generalized instruction that reproduces the successful workflow on future inputs. Replace variable user parameters (e.g. a train ID, station, city, URL, or topic) with {{Placeholder}} variables such as {{Train}} or {{Station}} so the user can fill them in each time.\n" +
            "- requirement: one of \"none\", \"text\", \"attachment\", or \"image\" (use \"image\" if the workflow needs a photo/image, \"attachment\" if it needs an attached file/document, \"text\" if the prompt uses {{Placeholder}} inputs or needs a variable text parameter, otherwise \"none\"; heuristic hint from this chat: \"" + fallbackReq + "\").\n" +
            "- bookmark: if the workflow relies on a specific public web service/website, return {\"url\": \"https://...\", \"title\": \"...\", \"description\": \"...\", \"tags\": [\"...\"]} for that main service (heuristic URL candidate: \"" + fallbackBookmarkUrl + "\"); otherwise null.\n" +
            "- Language: " + langHint + ".\n" +
            "Output strictly valid JSON with no extra prose.";

          const headers = { "Content-Type": "application/json" };
          const apiKey = (req && typeof req.apiKey === "string") ? req.apiKey.trim() : "";
          if (apiKey) {
            headers["Authorization"] = "Bearer " + apiKey;
          }

          try {
            const resp = await fetch("/v1/chat/completions", {
              method: "POST",
              headers,
              signal: controller.signal,
              body: JSON.stringify({
                model: (req && req.model) || "rkllm",
                stream: false,
                temperature: 0.2,
                max_tokens: 512,
                enable_thinking: false,
                chat_template_kwargs: { enable_thinking: false },
                messages: [
                  { role: "system", content: sysPrompt },
                  { role: "user", content: (req && req.transcript) || "" }
                ]
              })
            });
            if (!resp.ok) {
              const errBody = await resp.text().catch(() => "");
              throw new Error("HTTP " + resp.status + (errBody ? ": " + errBody.slice(0, 160) : ""));
            }
            const data = await resp.json();
            const content =
              (data && data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content) ||
              "";
            const result = parseShortcutCompressionOutput(content, fallbackReq, fallbackBookmarkUrl);
            if (activeCompressController === controller) {
              activeCompressController = null;
              if (app.ports.onShortcutCompressed) {
                app.ports.onShortcutCompressed.send(result);
              }
            }
          } catch (err) {
            if (activeCompressController === controller) {
              activeCompressController = null;
            }
            if (err && err.name === "AbortError") {
              return;
            }
            warn("shortcut compression failed", err);
            if (app.ports.onShortcutCompressed) {
              app.ports.onShortcutCompressed.send({
                ok: false,
                title: "",
                prompt: "",
                requirement: fallbackReq,
                error: err && err.message ? String(err.message) : "Request failed"
              });
            }
          }
        });
      }

      if (app.ports.abortTool) {
        app.ports.abortTool.subscribe(() => {
          if (activeToolFetchController) {
            activeToolFetchController.abort();
            activeToolFetchController = null;
          }
          for (const pending of pendingSandboxJobs.values()) {
            const cancelErr = new Error("Tool execution cancelled by user.");
            cancelErr.isCancelled = true;
            pending.reject(cancelErr);
          }
          pendingSandboxJobs.clear();
          if (sandboxReady && sandboxIframe && sandboxIframe.contentWindow) {
            sandboxIframe.contentWindow.postMessage({ type: "abort-tool" }, "*");
          }
        });
      }

      if (app.ports.resetPythonSandbox) {
        app.ports.resetPythonSandbox.subscribe(() => {
          pyodideWorkerInitialized = false;
          if (sandboxReady && sandboxIframe && sandboxIframe.contentWindow) {
            sandboxIframe.contentWindow.postMessage({ type: "reset-python" }, "*");
          }
        });
      }

      // --- Tool execution port ---
      if (app.ports.executeTool) {
        app.ports.executeTool.subscribe(async (req) => {
          const {
            callId,
            name,
            arguments: rawArgs,
            apiKey,
            files,
            availableTools,
            maxOutputChars,
            promptLanguage,
            privateMode,
            webSearchServices
          } = req;
          const outLimit = (typeof maxOutputChars === "number" && maxOutputChars >= 500) ? Math.floor(maxOutputChars) : 12000;
          const sandboxMaxChars = outLimit >= 12000 ? 24 * 1024 : outLimit;
          if (typeof apiKey === "string") {
            currentApiKey = apiKey;
          }
          const t0 = performance.now();
          let parsedArgs = {};
          try {
            parsedArgs = rawArgs ? JSON.parse(rawArgs) : {};
          } catch (_) {
            parsedArgs = {};
          }
          log("tool start", {
            callId,
            name,
            filesCount: files ? Object.keys(files).length : 0,
            url: (name === "web_fetch" || name === "web_browse") ? (parsedArgs.url || "") : undefined,
            query: name === "web_search" ? (parsedArgs.query || "") : undefined
          });
          const effPrivate = (privateMode === true || privateMode === "bookmarks")
            ? "bookmarks"
            : (String(privateMode || "").trim().toLowerCase() === "no_web" ? "no_web" : "off");
          const sendToolResult = (ok, output, images, filesOut, renderedWith) => {
            const safeImages = sanitizeToolImages(images);
            const safeFiles = sanitizeGeneratedFiles(filesOut);
            const backendTag = typeof renderedWith === "string" ? renderedWith : "";
            const elapsedMs = Math.max(0, Math.round(performance.now() - t0));
            log("tool done", {
              callId,
              name,
              ok,
              renderedWith: backendTag || undefined,
              ms: elapsedMs,
              outputChars: output ? output.length : 0,
              images: safeImages.length,
              files: safeFiles.length
            });
            app.ports.onToolResult.send({
              callId,
              ok,
              output,
              images: safeImages,
              files: safeFiles,
              renderedWith: backendTag,
              elapsedMs
            });
          };
          const coerceCode = (val) => {
            if (typeof val === "string") return val;
            if (val === undefined || val === null) return "";
            return JSON.stringify(val);
          };

          const availList = Array.isArray(availableTools)
            ? availableTools.filter((t) => typeof t === "string" && t)
            : null;
          if (availList !== null && !availList.includes(name)) {
            const availSuffix = availList.length > 0
              ? (". Available tools: " + availList.join(", "))
              : ". No tools are currently enabled.";
            warn("disabled tool requested", { name, availableTools: availList });
            sendToolResult(false, "Tool '" + name + "' is disabled or unavailable" + availSuffix, []);
            return;
          }

          try {
            if (name === "web_search") {
              if (effPrivate !== "off") {
                sendToolResult(
                  false,
                  effPrivate === "no_web"
                    ? "All web actions are disabled in private (no-web) mode."
                    : "web_search is disabled in private mode.",
                  [],
                  [],
                  ""
                );
                return;
              }
              const query = typeof parsedArgs.query === "string" ? parsedArgs.query : String(parsedArgs.query || "");
              const maxResults = Math.min(Math.max(1, Number(parsedArgs.max_results) || 5), 10);
              const searchBody = { query, max_results: maxResults };
              const reqLang = typeof parsedArgs.language === "string" && parsedArgs.language.trim()
                ? parsedArgs.language.trim()
                : (typeof promptLanguage === "string" && promptLanguage !== "auto" ? promptLanguage : "");
              if (reqLang) searchBody.language = reqLang;
              if (typeof parsedArgs.time_range === "string" && parsedArgs.time_range.trim()) {
                searchBody.time_range = parsedArgs.time_range.trim();
              }
              if (typeof parsedArgs.topic === "string" && parsedArgs.topic.trim()) {
                searchBody.topic = parsedArgs.topic.trim();
              }
              if (typeof parsedArgs.region === "string" && parsedArgs.region.trim()) {
                searchBody.region = parsedArgs.region.trim();
              }
              if (Array.isArray(webSearchServices)) {
                searchBody.services = webSearchServices;
              }
              const fetchCtrl = new AbortController();
              activeToolFetchController = fetchCtrl;
              let resp;
              try {
                resp = await fetchWithHarnessAuth(
                  "/v1/tools/search",
                  {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    signal: fetchCtrl.signal,
                    body: JSON.stringify(searchBody)
                  },
                  apiKey
                );
              } finally {
                if (activeToolFetchController === fetchCtrl) {
                  activeToolFetchController = null;
                }
              }
              const data = await resp.json().catch(() => ({}));
              if (!resp.ok) {
                const errMsg = (data && data.error && data.error.message) || ("HTTP " + resp.status);
                warn("web_search rejected/failed", { status: resp.status, errMsg });
                sendToolResult(false, "web_search error: " + errMsg, [], [], "");
                return;
              }
              sendToolResult(true, data.wrapped_content || "(no results)", [], [], data.backend || "");
              return;
            }

            if (name === "web_fetch" || name === "web_browse") {
              if (effPrivate === "no_web") {
                sendToolResult(false, "All web actions are disabled in private (no-web) mode.", [], [], "");
                return;
              }
              const isBrowse = name === "web_browse";
              const url = typeof parsedArgs.url === "string" ? parsedArgs.url : String(parsedArgs.url || "");
              const reqBody = {
                url,
                max_chars: Math.min(Math.max(500, Number(parsedArgs.max_chars) || outLimit), outLimit)
              };
              if (effPrivate === "bookmarks") {
                reqBody.private_mode = "bookmarks";
              }
              if (!isBrowse && typeof parsedArgs.query === "string" && parsedArgs.query.trim()) {
                reqBody.query = parsedArgs.query.trim();
              }
              if (isBrowse) {
                reqBody.mode = "browser";
                if (Array.isArray(parsedArgs.actions) && parsedArgs.actions.length > 0) {
                  reqBody.actions = parsedArgs.actions;
                }
              }
              const fetchCtrl = new AbortController();
              activeToolFetchController = fetchCtrl;
              let resp;
              try {
                resp = await fetchWithHarnessAuth(
                  "/v1/tools/fetch",
                  {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    signal: fetchCtrl.signal,
                    body: JSON.stringify(reqBody)
                  },
                  apiKey
                );
              } finally {
                if (activeToolFetchController === fetchCtrl) {
                  activeToolFetchController = null;
                }
              }
              const data = await resp.json().catch(() => ({}));
              if (!resp.ok) {
                const errMsg = (data && data.error && data.error.message) || ("HTTP " + resp.status);
                warn(name + " rejected/failed", { status: resp.status, errMsg });
                sendToolResult(false, name + " error: " + errMsg, [], [], "");
                return;
              }
              sendToolResult(
                true,
                data.wrapped_content || data.content || "(empty response)",
                [],
                [],
                data.rendered_with || ""
              );
              return;
            }

            if (name === "read_document") {
              const r = executeReadDocument(parsedArgs, files || {}, outLimit);
              sendToolResult(r.ok, r.output, []);
              return;
            }

            if (name === "search_document") {
              const r = executeSearchDocument(parsedArgs, files || {}, outLimit);
              sendToolResult(r.ok, r.output, []);
              return;
            }

            async function runPyodideSandbox({ code, filesIn, includeBinaryFiles, packages, optionalPackages, timeoutMs }) {
              const binaryFilesPayload = {};
              const transfer = [];
              if (includeBinaryFiles) {
                for (const [bname, bbuf] of binaryAttachments.entries()) {
                  const copy = bbuf.slice(0);
                  binaryFilesPayload[bname] = copy;
                  transfer.push(copy);
                }
              }
              const payload = {
                type: "run-python",
                code,
                files: filesIn || {},
                binaryFiles: binaryFilesPayload,
                packages: packages || [],
                optionalPackages: optionalPackages || [],
                timeoutMs: timeoutMs || 45000,
                maxOutputChars: sandboxMaxChars
              };
              if (!pyodideWorkerInitialized) {
                const core = await loadPyodideCoreAssets(apiKey);
                const clonedAssets = {};
                for (const [k, buf] of Object.entries(core)) {
                  const copy = buf.slice(0);
                  clonedAssets[k] = copy;
                  transfer.push(copy);
                }
                payload.assets = clonedAssets;
              }
              const res = await runInSandbox(payload, transfer);
              if (res.pyodideReady) {
                pyodideWorkerInitialized = true;
              }
              return res;
            }

            if (name === "run_python") {
              const code = coerceCode(parsedArgs.code);
              const packages = Array.isArray(parsedArgs.packages)
                ? parsedArgs.packages.map((p) => String(p || "").trim()).filter(Boolean)
                : (typeof parsedArgs.packages === "string"
                    ? parsedArgs.packages.split(/[\s,]+/).map((p) => p.trim()).filter(Boolean)
                    : []);
              const res = await runPyodideSandbox({
                code,
                filesIn: files || {},
                includeBinaryFiles: true,
                packages,
                optionalPackages: [],
                timeoutMs: 45000
              });
              sendToolResult(
                Boolean(res.ok),
                formatSandboxOutput(res, sandboxMaxChars),
                res.images || [],
                res.files || []
              );
              return;
            }

            if (name === "create_pdf") {
              const rawContent = parsedArgs.content !== undefined
                ? parsedArgs.content
                : (parsedArgs.markdown !== undefined ? parsedArgs.markdown : parsedArgs.text);
              const content = typeof rawContent === "string"
                ? rawContent
                : (rawContent === undefined || rawContent === null ? "" : JSON.stringify(rawContent, null, 2));
              if (!content.trim()) {
                sendToolResult(false, "create_pdf requires a non-empty 'content' string.", []);
                return;
              }
              const filename = typeof parsedArgs.filename === "string" && parsedArgs.filename.trim()
                ? parsedArgs.filename.trim()
                : "document.pdf";
              const title = typeof parsedArgs.title === "string" ? parsedArgs.title.trim() : "";
              const createPdfCode = [
                "import json",
                '_spec = json.loads(FILES["__create_pdf_input.json"])',
                "_res = markdown_to_pdf(",
                '    _spec.get("content", ""),',
                '    filename=_spec.get("filename") or "document.pdf",',
                '    title=_spec.get("title") or "",',
                ")",
                "print(f\"Created PDF: {_res['filename']} ({_res['bytes']} bytes, {_res['pages']} page(s), engine={_res['engine']})\")"
              ].join("\n");
              const res = await runPyodideSandbox({
                code: createPdfCode,
                filesIn: {
                  ...(files || {}),
                  "__create_pdf_input.json": JSON.stringify({ content, filename, title })
                },
                includeBinaryFiles: false,
                packages: [],
                optionalPackages: ["fpdf2"],
                timeoutMs: 30000
              });
              sendToolResult(
                Boolean(res.ok),
                formatSandboxOutput(res, sandboxMaxChars),
                res.images || [],
                res.files || []
              );
              return;
            }

            if (name === "render_pdf") {
              const rawContent = parsedArgs.content !== undefined
                ? parsedArgs.content
                : (parsedArgs.html !== undefined ? parsedArgs.html : parsedArgs.markdown);
              const content = typeof rawContent === "string" ? rawContent : "";
              if (!content.trim()) {
                sendToolResult(false, "render_pdf requires non-empty HTML or Markdown 'content'.", []);
                return;
              }
              const title = typeof parsedArgs.title === "string" && parsedArgs.title.trim()
                ? parsedArgs.title.trim()
                : "Document";
              let outName = typeof parsedArgs.filename === "string" && parsedArgs.filename.trim()
                ? parsedArgs.filename.trim().replace(/[\\/]/g, "_")
                : (title.replace(/[^\w.-]+/g, "_") + ".pdf");
              if (!outName.toLowerCase().endsWith(".pdf")) outName += ".pdf";
              const resp = await fetchWithHarnessAuth("/v1/tools/render-pdf", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ content, title })
              }, apiKey);
              if (!resp.ok) {
                let errMsg = "HTTP " + resp.status;
                try {
                  const errJson = await resp.json();
                  if (errJson && errJson.error && errJson.error.message) errMsg = errJson.error.message;
                } catch (_) {}
                sendToolResult(false, "render_pdf failed: " + errMsg, []);
                return;
              }
              const buf = await resp.arrayBuffer();
              const u8 = new Uint8Array(buf);
              const b64 = uint8ToBase64(u8);
              sendToolResult(
                true,
                "Rendered PDF: " + outName + " (" + u8.byteLength + " bytes, engine=chromium-sandbox)",
                [],
                [{
                  name: outName,
                  mime: "application/pdf",
                  size: u8.byteLength,
                  dataUrl: "data:application/pdf;base64," + b64
                }]
              );
              return;
            }

            if (name === "check_finnish") {
              const text = typeof parsedArgs.text === "string" ? parsedArgs.text : "";
              if (!text.trim()) {
                sendToolResult(false, "check_finnish requires non-empty Finnish 'text'.", []);
                return;
              }
              const checkGrammar = parsedArgs.check_grammar !== undefined ? Boolean(parsedArgs.check_grammar) : true;
              const resp = await fetchWithHarnessAuth("/v1/tools/check-finnish", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ text, check_grammar: checkGrammar })
              }, apiKey);
              if (!resp.ok) {
                let errMsg = "HTTP " + resp.status;
                try {
                  const errJson = await resp.json();
                  if (errJson && errJson.error && errJson.error.message) errMsg = errJson.error.message;
                } catch (_) {}
                sendToolResult(false, "check_finnish failed: " + errMsg, []);
                return;
              }
              const resJson = await resp.json();
              sendToolResult(true, JSON.stringify(resJson), [], [], "voikko");
              return;
            }

            const availList = Array.isArray(availableTools)
              ? availableTools.filter((t) => typeof t === "string" && t)
              : [];
            const availSuffix = availList.length > 0
              ? (". Available tools: " + availList.join(", "))
              : "";
            warn("unknown tool requested", { name, availableTools: availList });
            sendToolResult(false, "Unknown tool: " + name + availSuffix, []);
          } catch (err) {
            if (err && (err.name === "AbortError" || err.isCancelled)) {
              warn("tool execution cancelled", name);
              return;
            }
            logErr("tool execution exception", name, err);
            sendToolResult(
              false,
              "Tool execution error: " + ((err && err.message) ? err.message : String(err)),
              []
            );
          }
        });
      }

      // --- Chat streaming SSE port ---
      if (app.ports.startStream) {
        app.ports.startStream.subscribe(async (req) => {
          if (activeController) {
            activeController.abort();
          }
          const controller = new AbortController();
          activeController = controller;
          const startedAt = performance.now();

          const headers = {
            "Content-Type": "application/json",
            ...authHeaders(req && req.apiKey)
          };

          const body = {
            model: req.model || "rkllm",
            messages: req.messages,
            stream: true,
            stream_options: { include_usage: true },
            enable_thinking: Boolean(req.enableThinking),
            chat_template_kwargs: { enable_thinking: Boolean(req.enableThinking) }
          };
          if (typeof req.temperature === "number" && Number.isFinite(req.temperature)) {
            body.temperature = req.temperature;
          }
          if (req.promptCacheKey && String(req.promptCacheKey).trim()) {
            body.prompt_cache_key = String(req.promptCacheKey).trim();
          }
          if (req.maxTokens && req.maxTokens > 0) {
            body.max_tokens = req.maxTokens;
          }
          if (req.maxThinkingTokens && req.maxThinkingTokens > 0) {
            body.max_thinking_tokens = Math.floor(req.maxThinkingTokens);
          }
          if (Array.isArray(req.tools) && req.tools.length > 0) {
            body.tools = req.tools;
          }
          log("stream start", {
            model: body.model,
            messages: Array.isArray(body.messages) ? body.messages.length : 0,
            thinking: Boolean(req.enableThinking),
            tools: Array.isArray(req.tools) ? req.tools.map((t) => t.function && t.function.name) : []
          });

          try {
            const resp = await fetch("/v1/chat/completions", {
              method: "POST",
              headers,
              body: JSON.stringify(body),
              signal: controller.signal
            });

            if (!resp.ok) {
              let msg = "HTTP " + resp.status;
              try {
                const errJson = await resp.json();
                if (errJson && errJson.error && errJson.error.message) {
                  msg = errJson.error.message;
                }
              } catch (_) {}
              app.ports.onStreamEvent.send({ type: "error", message: msg });
              return;
            }

            if (!resp.body) {
              app.ports.onStreamEvent.send({ type: "error", code: "stream_unavailable", message: "Streaming body unavailable" });
              return;
            }

            const reader = resp.body.getReader();
            const decoder = new TextDecoder("utf-8");
            let buffer = "";
            let promptTokens = 0;
            let cachedTokens = 0;
            let completionTokens = 0;
            let queueMs = 0;
            let prefillMs = 0;
            let decodeMs = 0;
            let finishReason = "stop";
            const accumulatedTools = new Map();

            while (true) {
              const { value, done } = await reader.read();
              if (done) break;
              buffer += decoder.decode(value, { stream: true });
              const lines = buffer.split(/\r?\n/);
              buffer = lines.pop() || "";

              for (const rawLine of lines) {
                const line = rawLine.trim();
                if (!line.startsWith("data:")) continue;
                const data = line.slice(5).trim();
                if (!data || data === "[DONE]") continue;
                try {
                  const ev = JSON.parse(data);
                  if (ev.error) {
                    const errMsg = typeof ev.error === "string"
                      ? ev.error
                      : (ev.error.message || JSON.stringify(ev.error));
                    logErr("stream error event", ev.error);
                    app.ports.onStreamEvent.send({ type: "error", message: errMsg });
                    return;
                  }
                  if (ev.usage) {
                    promptTokens = ev.usage.prompt_tokens || promptTokens;
                    completionTokens = ev.usage.completion_tokens || completionTokens;
                    if (
                      ev.usage.prompt_tokens_details &&
                      typeof ev.usage.prompt_tokens_details.cached_tokens === "number"
                    ) {
                      cachedTokens = ev.usage.prompt_tokens_details.cached_tokens;
                    }
                    if (ev.usage.timings && typeof ev.usage.timings === "object") {
                      if (typeof ev.usage.timings.queue_ms === "number") queueMs = Math.round(ev.usage.timings.queue_ms);
                      if (typeof ev.usage.timings.prefill_ms === "number") prefillMs = Math.round(ev.usage.timings.prefill_ms);
                      if (typeof ev.usage.timings.decode_ms === "number") decodeMs = Math.round(ev.usage.timings.decode_ms);
                    }
                  }
                  const choice = ev.choices && ev.choices[0];
                  if (choice && choice.finish_reason) {
                    finishReason = choice.finish_reason;
                  }
                  if (choice && choice.delta) {
                    if (choice.delta.reasoning_content) {
                      app.ports.onStreamEvent.send({
                        type: "reasoning",
                        text: choice.delta.reasoning_content
                      });
                    }
                    if (choice.delta.content) {
                      app.ports.onStreamEvent.send({
                        type: "content",
                        text: choice.delta.content
                      });
                    }
                    if (Array.isArray(choice.delta.tool_calls)) {
                      for (const tc of choice.delta.tool_calls) {
                        const idx = tc.index || 0;
                        let entry = accumulatedTools.get(idx);
                        if (!entry) {
                          entry = { id: tc.id || ("call_" + idx), name: "", arguments: "" };
                          accumulatedTools.set(idx, entry);
                        }
                        if (tc.id) entry.id = tc.id;
                        if (tc.function && tc.function.name) entry.name += tc.function.name;
                        if (tc.function && tc.function.arguments) entry.arguments += tc.function.arguments;
                      }
                    }
                  }
                } catch (_) {}
              }
            }

            for (const entry of accumulatedTools.values()) {
              if (entry.name) {
                app.ports.onStreamEvent.send({
                  type: "tool_call",
                  id: entry.id,
                  name: entry.name,
                  arguments: entry.arguments || "{}"
                });
              }
            }

            const elapsedMs = Math.max(1, Math.round(performance.now() - startedAt));
            log("stream done", {
              finishReason,
              promptTokens,
              cachedTokens,
              completionTokens,
              toolCalls: accumulatedTools.size,
              elapsedMs
            });
            app.ports.onStreamEvent.send({
              type: "done",
              promptTokens,
              cachedTokens,
              completionTokens,
              elapsedMs,
              queueMs,
              prefillMs,
              decodeMs,
              finishReason
            });
          } catch (err) {
            if (err && err.name === "AbortError") {
              const elapsedMs = Math.max(1, Math.round(performance.now() - startedAt));
              warn("stream aborted", { elapsedMs });
              app.ports.onStreamEvent.send({ type: "aborted", elapsedMs });
            } else {
              logErr("stream error", err);
              app.ports.onStreamEvent.send({
                type: "error",
                code: (err && err.message) ? "" : "network_error",
                message: (err && err.message) ? err.message : "Network error"
              });
            }
          } finally {
            if (activeController === controller) {
              activeController = null;
            }
          }
        });
      }

      // --- Async detached chat jobs + live adaptive /health polling ---
      const activeJobStreams = new Map();

      function normalizeJobToolCalls(list) {
        if (!Array.isArray(list)) return [];
        const out = [];
        for (const tc of list) {
          if (!tc || typeof tc !== "object") continue;
          const fn = tc.function && typeof tc.function === "object" ? tc.function : tc;
          const name = typeof fn.name === "string" ? fn.name : "";
          if (!name) continue;
          const args = typeof fn.arguments === "string"
            ? fn.arguments
            : (fn.arguments !== undefined ? JSON.stringify(fn.arguments) : "{}");
          out.push({
            id: typeof tc.id === "string" && tc.id ? tc.id : ("call_" + out.length),
            name,
            arguments: args
          });
        }
        return out;
      }

      function normalizeJobStats(usage, elapsedMs) {
        const u = usage && typeof usage === "object" ? usage : {};
        const cached = (u.prompt_tokens_details && typeof u.prompt_tokens_details.cached_tokens === "number")
          ? u.prompt_tokens_details.cached_tokens
          : 0;
        const timings = u.timings && typeof u.timings === "object" ? u.timings : {};
        return {
          promptTokens: typeof u.prompt_tokens === "number" ? u.prompt_tokens : 0,
          cachedTokens: cached,
          completionTokens: typeof u.completion_tokens === "number" ? u.completion_tokens : 0,
          elapsedMs: Math.max(0, Math.round(Number(elapsedMs) || 0)),
          queueMs: Math.max(0, Math.round(Number(timings.queue_ms) || 0)),
          prefillMs: Math.max(0, Math.round(Number(timings.prefill_ms) || 0)),
          decodeMs: Math.max(0, Math.round(Number(timings.decode_ms) || 0))
        };
      }

      function normalizeJobTurn(turn) {
        const t = turn && typeof turn === "object" ? turn : {};
        const stats = normalizeJobStats(t.usage, t.elapsed_ms);
        const results = Array.isArray(t.tool_results)
          ? t.tool_results.map((r) => ({
              callId: String((r && r.tool_call_id) || ""),
              name: String((r && r.name) || ""),
              ok: r && r.ok !== undefined ? Boolean(r.ok) : true,
              output: String((r && r.output) || ""),
              renderedWith: String((r && r.rendered_with) || ""),
              elapsedMs: Math.max(0, Math.round(Number(r && r.elapsed_ms) || 0)),
              images: Array.isArray(r && r.images) ? r.images.filter((x) => typeof x === "string") : [],
              files: Array.isArray(r && r.files) ? r.files : []
            }))
          : [];
        return {
          content: typeof t.content === "string" ? t.content : "",
          reasoning: typeof t.reasoning_content === "string" ? t.reasoning_content : "",
          toolCalls: normalizeJobToolCalls(t.tool_calls),
          ...stats,
          toolResults: results
        };
      }

      function closeLocalJobStream(convId) {
        const existing = activeJobStreams.get(convId);
        if (!existing) return;
        existing.closed = true;
        if (existing.retryTimer) {
          clearTimeout(existing.retryTimer);
          existing.retryTimer = null;
        }
        if (existing.controller) {
          try { existing.controller.abort(); } catch (_) {}
        }
        activeJobStreams.delete(convId);
      }

      async function attachJobStream({ convId, messageId, jobId, afterSeq, apiKey, retryDelayMs, force }) {
        if (!convId || !jobId) return;
        const existing = activeJobStreams.get(convId);
        if (!force && existing && existing.jobId === jobId && !existing.closed && !existing.retryTimer) {
          return;
        }
        closeLocalJobStream(convId);

        const controller = new AbortController();
        const state = {
          convId,
          messageId,
          jobId,
          lastSeq: Math.max(0, Number(afterSeq) || 0),
          apiKey: apiKey || currentApiKey || "",
          controller,
          closed: false,
          retryTimer: null,
          retryDelayMs: retryDelayMs || 3000
        };
        activeJobStreams.set(convId, state);
        scheduleHealthPoll(true);

        const headers = authHeaders(state.apiKey);
        const url = "/v1/chat/jobs/" + encodeURIComponent(jobId) + "/events?after=" + state.lastSeq;
        log("job attach", { convId, jobId, afterSeq: state.lastSeq });

        let reachedTerminal = false;
        try {
          const resp = await fetch(url, {
            method: "GET",
            headers,
            cache: "no-store",
            signal: controller.signal
          });

          if (state.closed) return;

          if (resp.status === 404) {
            reachedTerminal = true;
            activeJobStreams.delete(convId);
            app.ports.onJobEvent.send({ type: "missing", convId, messageId, jobId });
            return;
          }

          if (!resp.ok) {
            let msg = "HTTP " + resp.status;
            try {
              const errJson = await resp.json();
              if (errJson && errJson.error && errJson.error.message) {
                msg = errJson.error.message;
              }
            } catch (_) {}
            if (resp.status === 401 || resp.status === 403) {
              reachedTerminal = true;
              activeJobStreams.delete(convId);
              app.ports.onJobEvent.send({ type: "error", convId, messageId, message: msg });
              return;
            }
            throw new Error(msg);
          }

          if (!resp.body) {
            throw new Error("Streaming body unavailable");
          }

          // Connected cleanly; reset backoff.
          state.retryDelayMs = 3000;
          const reader = resp.body.getReader();
          const decoder = new TextDecoder("utf-8");
          let buffer = "";

          while (true) {
            const { value, done } = await reader.read();
            if (done || state.closed) break;
            buffer += decoder.decode(value, { stream: true });
            const lines = buffer.split(/\r?\n/);
            buffer = lines.pop() || "";

            for (const rawLine of lines) {
              const line = rawLine.trim();
              if (!line.startsWith("data:")) continue;
              const data = line.slice(5).trim();
              if (!data || data === "[DONE]") continue;
              try {
                const ev = JSON.parse(data);
                if (typeof ev.seq === "number" && ev.seq > state.lastSeq) {
                  state.lastSeq = ev.seq;
                }
                if (ev.type === "snapshot" && ev.job) {
                  const j = ev.job;
                  if (typeof j.seq === "number" && j.seq > state.lastSeq) {
                    state.lastSeq = j.seq;
                  }
                  const errMsg = j.error && typeof j.error === "object"
                    ? (j.error.message || JSON.stringify(j.error))
                    : (typeof j.error === "string" ? j.error : null);
                  const stats = normalizeJobStats(j.usage, j.elapsed_ms);
                  if (j.status === "completed" || j.status === "failed" || j.status === "cancelled") {
                    reachedTerminal = true;
                  }
                  app.ports.onJobEvent.send({
                    type: "snapshot",
                    convId,
                    messageId,
                    jobId: j.job_id || jobId,
                    status: j.status || "queued",
                    queuePosition: typeof j.queue_position === "number" ? j.queue_position : null,
                    queueDepth: typeof j.queue_depth === "number" ? j.queue_depth : 0,
                    seq: typeof j.seq === "number" ? j.seq : state.lastSeq,
                    content: typeof j.content === "string" ? j.content : "",
                    reasoning: typeof j.reasoning_content === "string" ? j.reasoning_content : "",
                    toolCalls: normalizeJobToolCalls(j.tool_calls),
                    turns: Array.isArray(j.turns) ? j.turns.map(normalizeJobTurn) : [],
                    ...stats,
                    errorMessage: errMsg
                  });
                } else if (ev.type === "tool_turn" && ev.turn) {
                  app.ports.onJobEvent.send({
                    type: "tool_turn",
                    convId,
                    messageId,
                    seq: typeof ev.seq === "number" ? ev.seq : state.lastSeq,
                    turn: normalizeJobTurn(ev.turn)
                  });
                } else if (ev.type === "status") {
                  app.ports.onJobEvent.send({
                    type: "status",
                    convId,
                    status: ev.status || "queued",
                    queuePosition: typeof ev.queue_position === "number" ? ev.queue_position : null,
                    queueDepth: typeof ev.queue_depth === "number" ? ev.queue_depth : 0,
                    seq: typeof ev.seq === "number" ? ev.seq : state.lastSeq
                  });
                } else if (ev.type === "delta" && ev.delta) {
                  app.ports.onJobEvent.send({
                    type: "delta",
                    convId,
                    messageId,
                    seq: typeof ev.seq === "number" ? ev.seq : state.lastSeq,
                    content: typeof ev.delta.content === "string" ? ev.delta.content : "",
                    reasoning: typeof ev.delta.reasoning_content === "string" ? ev.delta.reasoning_content : "",
                    toolCalls: normalizeJobToolCalls(ev.delta.tool_calls)
                  });
                } else if (ev.type === "done") {
                  reachedTerminal = true;
                  const stats = normalizeJobStats(ev.usage, ev.elapsed_ms);
                  log("job done", { convId, jobId, ...stats, finishReason: ev.finish_reason });
                  app.ports.onJobEvent.send({
                    type: "done",
                    convId,
                    messageId,
                    ...stats,
                    finishReason: ev.finish_reason || "stop"
                  });
                } else if (ev.type === "cancelled") {
                  reachedTerminal = true;
                  warn("job cancelled", { convId, jobId });
                  app.ports.onJobEvent.send({
                    type: "cancelled",
                    convId,
                    messageId,
                    elapsedMs: Math.max(0, Math.round(Number(ev.elapsed_ms) || 0))
                  });
                } else if (ev.type === "error") {
                  reachedTerminal = true;
                  const errMsg = ev.error && typeof ev.error === "object"
                    ? (ev.error.message || JSON.stringify(ev.error))
                    : (typeof ev.error === "string" ? ev.error : "");
                  logErr("job error", { convId, jobId, errMsg });
                  app.ports.onJobEvent.send({
                    type: "error",
                    convId,
                    messageId,
                    code: errMsg ? "" : "job_failed",
                    message: errMsg || "Job failed"
                  });
                }
              } catch (_) {}
            }
          }
        } catch (err) {
          if (state.closed || (err && err.name === "AbortError")) {
            return;
          }
          warn("job stream disconnected (server keeps running)", {
            convId,
            jobId,
            err: (err && err.message) ? err.message : String(err)
          });
        } finally {
          if (reachedTerminal) {
            if (activeJobStreams.get(convId) === state) {
              activeJobStreams.delete(convId);
            }
            scheduleHealthPoll(false);
          } else if (!state.closed && activeJobStreams.get(convId) === state) {
            app.ports.onJobEvent.send({ type: "disconnected", convId, messageId, jobId });
            const nextDelay = Math.min(12000, Math.round(state.retryDelayMs * 1.5));
            state.retryTimer = setTimeout(() => {
              state.retryTimer = null;
              if (state.closed || activeJobStreams.get(convId) !== state) return;
              if (document.visibilityState === "hidden" || navigator.onLine === false) return;
              attachJobStream({
                convId,
                messageId,
                jobId,
                afterSeq: state.lastSeq,
                apiKey: state.apiKey,
                retryDelayMs: nextDelay,
                force: true
              });
            }, state.retryDelayMs);
          }
        }
      }

      function uint8ToBase64(bytes) {
        const chunkSize = 0x8000;
        const parts = [];
        for (let i = 0; i < bytes.length; i += chunkSize) {
          parts.push(String.fromCharCode.apply(null, bytes.subarray(i, i + chunkSize)));
        }
        return btoa(parts.join(""));
      }

      if (app.ports.submitAsyncJob) {
        app.ports.submitAsyncJob.subscribe(async (payload) => {
          const { convId, messageId, clientRequestId, request: req } = payload;
          const headers = {
            "Content-Type": "application/json",
            ...authHeaders(req && req.apiKey)
          };
          const reqTools = req && Array.isArray(req.tools) ? req.tools : [];
          const hasServerAutoTool = reqTools.some((t) => {
            const fnName = (t && t.function && t.function.name) || (t && t.name) || "";
            return (
              fnName === "web_search" ||
              fnName === "web_fetch" ||
              fnName === "web_browse" ||
              fnName === "render_pdf" ||
              fnName === "check_finnish" ||
              fnName === "run_python" ||
              fnName === "read_document" ||
              fnName === "search_document"
            );
          });
          const needsAttachments = reqTools.some((t) => {
            const fnName = (t && t.function && t.function.name) || (t && t.name) || "";
            return fnName === "run_python" || fnName === "read_document" || fnName === "search_document";
          });
          const body = {
            model: (req && req.model) || "rkllm",
            messages: (req && req.messages) || [],
            enable_thinking: Boolean(req && req.enableThinking),
            chat_template_kwargs: { enable_thinking: Boolean(req && req.enableThinking) },
            client_request_id: clientRequestId,
            server_auto_tools: hasServerAutoTool,
            confirm_web_tools: Boolean(req && req.confirmWebTools),
            max_tool_rounds: 5,
            tool_max_chars: (req && typeof req.maxOutputChars === "number" && req.maxOutputChars >= 500)
              ? Math.floor(req.maxOutputChars)
              : 12000
          };
          if (needsAttachments) {
            const attachments = [];
            const maxAttachmentBytes = 20 * 1024 * 1024;
            let totalAttBytes = 0;
            const seenNames = new Set();
            if (Array.isArray(req && req.attachedTextFiles)) {
              for (const f of req.attachedTextFiles) {
                if (!f || typeof f.name !== "string" || typeof f.content !== "string") continue;
                const byteLen = new TextEncoder().encode(f.content).length;
                if (attachments.length >= 16 || totalAttBytes + byteLen > maxAttachmentBytes) break;
                attachments.push({ name: f.name, content: f.content });
                totalAttBytes += byteLen;
                seenNames.add(f.name);
              }
            }
            if (Array.isArray(req && req.attachedFileNames)) {
              for (const fname of req.attachedFileNames) {
                if (typeof fname !== "string" || seenNames.has(fname)) continue;
                const buf = binaryAttachments.get(fname);
                if (!buf) continue;
                const u8 = new Uint8Array(buf);
                if (attachments.length >= 16 || totalAttBytes + u8.byteLength > maxAttachmentBytes) break;
                attachments.push({ name: fname, data_base64: uint8ToBase64(u8) });
                totalAttBytes += u8.byteLength;
                seenNames.add(fname);
              }
            }
            if (attachments.length > 0) {
              body.attachments = attachments;
            }
          }
          if (req && typeof req.promptLanguage === "string" && req.promptLanguage && req.promptLanguage !== "auto") {
            body.prompt_language = req.promptLanguage;
          }
          if (req && Array.isArray(req.webSearchServices)) {
            body.web_search_services = req.webSearchServices;
          }
          if (req && req.privateMode && req.privateMode !== "off") {
            body.private_mode = req.privateMode;
          }
          if (req && typeof req.temperature === "number" && Number.isFinite(req.temperature)) {
            body.temperature = req.temperature;
          }
          if (req && req.promptCacheKey && String(req.promptCacheKey).trim()) {
            body.prompt_cache_key = String(req.promptCacheKey).trim();
          }
          if (req && req.maxTokens && req.maxTokens > 0) {
            body.max_tokens = req.maxTokens;
          }
          if (req && req.maxThinkingTokens && req.maxThinkingTokens > 0) {
            body.max_thinking_tokens = Math.floor(req.maxThinkingTokens);
          }
          if (reqTools.length > 0) {
            body.tools = reqTools;
          }
          log("job submit", {
            convId,
            model: body.model,
            messages: body.messages.length,
            clientRequestId
          });
          try {
            const drainRes = await withOutboxDrainLock(async () => {
              const resp = hasServerAutoTool
                ? await fetchWithHarnessAuth("/v1/chat/jobs", {
                    method: "POST",
                    headers,
                    body: JSON.stringify(body)
                  }, req && req.apiKey)
                : await fetch("/v1/chat/jobs", {
                    method: "POST",
                    headers,
                    body: JSON.stringify(body)
                  });
              const data = await resp.json().catch(() => ({}));
              return { resp, data };
            });
            if (drainRes && drainRes.skipped) return;
            const { resp, data } = drainRes;
            if (!resp.ok) {
              const errMsg = (data && data.error && data.error.message) || ("HTTP " + resp.status);
              logErr("job submit failed", { status: resp.status, errMsg });
              emitJobEvent({ type: "error", convId, messageId, message: errMsg });
              return;
            }
            const jobId = data.job_id || data.id;
            if (!jobId) {
              emitJobEvent({ type: "error", convId, messageId, code: "missing_job_id", message: "Server did not return a job ID." });
              return;
            }
            emitJobEvent({
              type: "created",
              convId,
              messageId,
              jobId,
              status: data.status || "queued",
              queuePosition: typeof data.queue_position === "number" ? data.queue_position : null,
              queueDepth: typeof data.queue_depth === "number" ? data.queue_depth : 0,
              seq: typeof data.seq === "number" ? data.seq : 0,
              clientRequestId: clientRequestId || ""
            });
            attachJobStream({
              convId,
              messageId,
              jobId,
              afterSeq: 0,
              apiKey: req && req.apiKey
            });
          } catch (err) {
            logErr("job submit network error", err);
            registerBackgroundSync();
            scheduleHealthPoll(true);
            emitJobEvent({
              type: "error",
              convId,
              messageId,
              code: (err && err.message) ? "" : "job_submit_network",
              message: (err && err.message) ? err.message : "Network error submitting job"
            });
          }
        });
      }

      if (app.ports.attachJob) {
        app.ports.attachJob.subscribe((req) => {
          if (!req || !req.jobId || !req.convId) return;
          attachJobStream({
            convId: req.convId,
            messageId: req.messageId,
            jobId: req.jobId,
            afterSeq: req.afterSeq || 0,
            apiKey: req.apiKey
          });
        });
      }

      if (app.ports.cancelJob) {
        app.ports.cancelJob.subscribe(async (req) => {
          if (!req || !req.jobId || !req.convId) return;
          triggerHaptic(12);
          closeLocalJobStream(req.convId);
          try {
            const resp = await fetch("/v1/chat/jobs/" + encodeURIComponent(req.jobId) + "/cancel", {
              method: "POST",
              headers: authHeaders(req.apiKey)
            });
            const data = await resp.json().catch(() => ({}));
            app.ports.onJobEvent.send({
              type: "cancelled",
              convId: req.convId,
              messageId: Number(req.messageId) || 0,
              elapsedMs: Math.max(0, Math.round(Number(data.elapsed_ms) || 0))
            });
          } catch (err) {
            warn("job cancel request failed", err);
            app.ports.onJobEvent.send({
              type: "cancelled",
              convId: req.convId,
              messageId: Number(req.messageId) || 0,
              elapsedMs: 0
            });
          }
        });
      }

      if (app.ports.fetchPyodideAvailable) {
        app.ports.fetchPyodideAvailable.subscribe(async (apiKey) => {
          try {
            const resp = await fetchWithHarnessAuth(
              "/vendor/pyodide/available",
              { cache: "no-store" },
              apiKey
            );
            if (!resp.ok) return;
            const data = await resp.json();
            if (app.ports.onPyodideAvailable) {
              app.ports.onPyodideAvailable.send(data);
            }
          } catch (err) {
            warn("pyodide available fetch failed", err);
          }
        });
      }

      // Adaptive visibility-aware /health polling with exponential backoff (2s -> 4s -> 8s -> 30s)
      let healthPollTimer = null;
      let lastHealthFast = false;
      let healthBackoffMs = 2000;

      async function pollHealthOnce() {
        if (navigator.onLine === false) {
          if (app.ports.onHealthUpdate) {
            app.ports.onHealthUpdate.send({ ok: false });
          }
          return false;
        }
        try {
          const resp = await fetch("/health", { cache: "no-store", headers: authHeaders() });
          if (!resp.ok) throw new Error("HTTP " + resp.status);
          const data = await resp.json();
          if (typeof data.api_key_required === "boolean") {
            serverApiKeyRequired = data.api_key_required;
          }
          healthBackoffMs = 2000;
          const isFast = Boolean(
            data.busy ||
            (data.queued && data.queued > 0) ||
            data.switching_to ||
            activeJobStreams.size > 0 ||
            (data.batches && data.batches.active_batches > 0)
          );
          lastHealthFast = isFast;
          if (app.ports.onHealthUpdate) {
            app.ports.onHealthUpdate.send({ ok: true, data });
          }
          return true;
        } catch (_) {
          lastHealthFast = activeJobStreams.size > 0;
          healthBackoffMs = Math.min(30000, healthBackoffMs * 2);
          if (app.ports.onHealthUpdate) {
            app.ports.onHealthUpdate.send({ ok: false });
          }
          return false;
        }
      }

      function scheduleHealthPoll(forceFast) {
        if (healthPollTimer) {
          clearTimeout(healthPollTimer);
          healthPollTimer = null;
        }
        if (document.visibilityState === "hidden") return;
        const fast = Boolean(forceFast || lastHealthFast || activeJobStreams.size > 0);
        const delay = fast ? 1500 : Math.max(8000, healthBackoffMs);
        healthPollTimer = setTimeout(async () => {
          healthPollTimer = null;
          if (document.visibilityState === "hidden") return;
          await pollHealthOnce();
          scheduleHealthPoll(false);
        }, delay);
      }

      let reconnectDebounceTimer = null;
      function emitReconnectDebounced() {
        if (!app.ports.onReconnect) return;
        if (reconnectDebounceTimer) return;
        reconnectDebounceTimer = setTimeout(() => {
          reconnectDebounceTimer = null;
          if (app.ports.onReconnect) {
            app.ports.onReconnect.send(null);
          }
        }, 400);
      }

      if ("serviceWorker" in navigator) {
        navigator.serviceWorker.addEventListener("message", (event) => {
          if (event.data && event.data.type === "rkllm-outbox-sync") {
            pollHealthOnce().then((ok) => {
              if (ok) {
                emitReconnectDebounced();
              }
            });
          }
        });
      }

      document.addEventListener("visibilitychange", () => {
        if (document.visibilityState === "visible") {
          emitClockTick();
          pollHealthOnce().then(() => scheduleHealthPoll(false));
          emitReconnectDebounced();
        } else if (healthPollTimer) {
          clearTimeout(healthPollTimer);
          healthPollTimer = null;
        }
      });

      window.addEventListener("online", () => {
        log("browser online; refreshing health and reattaching jobs");
        pollHealthOnce().then(() => scheduleHealthPoll(true));
        emitReconnectDebounced();
      });

      window.addEventListener("offline", () => {
        warn("browser offline");
        if (app.ports.onHealthUpdate) {
          app.ports.onHealthUpdate.send({ ok: false });
        }
      });

      scheduleHealthPoll(false);

      // Accessibility: Escape closes open drawer/queue panel, focus management for drawer,
      // hardware/gesture Back button support for overlays, and arrow-key navigation for ARIA controls.
      let wasSidebarOpen = false;
      let overlayHistoryPushed = false;
      let handlingPopstate = false;
      let ignoringNextPopstate = false;
      let overlayCheckRaf = null;

      if (window.history && window.history.state && window.history.state.rkllmOverlay) {
        try {
          window.history.replaceState(null, "");
        } catch (_) {}
      }

      function hasAnyOverlayOpen() {
        return Boolean(
          document.querySelector('button[data-lightbox-close]') ||
          document.querySelector('button[data-sheet-close]') ||
          document.querySelector('button[data-shortcut-modal-close]') ||
          document.querySelector('button[data-bookmark-modal-close]') ||
          document.querySelector('#sidebar-drawer.open') ||
          document.querySelector('.queue-panel button[data-queue-close]')
        );
      }

      function closeTopOverlay() {
        const lightboxClose = document.querySelector('button[data-lightbox-close]');
        if (lightboxClose) {
          lightboxClose.click();
          return true;
        }
        const sheetClose = document.querySelector('button[data-sheet-close]');
        if (sheetClose) {
          sheetClose.click();
          return true;
        }
        const shortcutClose = document.querySelector('button[data-shortcut-modal-close]');
        if (shortcutClose) {
          shortcutClose.click();
          return true;
        }
        const bookmarkClose = document.querySelector('button[data-bookmark-modal-close]');
        if (bookmarkClose) {
          bookmarkClose.click();
          return true;
        }
        const sidebar = document.getElementById("sidebar-drawer");
        if (sidebar && sidebar.classList.contains("open")) {
          const closeBtn = sidebar.querySelector('button[data-drawer-close]');
          if (closeBtn) {
            closeBtn.click();
            return true;
          }
        }
        const queueClose = document.querySelector('.queue-panel button[data-queue-close]');
        if (queueClose) {
          queueClose.click();
          const queuePill = document.querySelector(".queue-pill");
          if (queuePill) queuePill.focus();
          return true;
        }
        return false;
      }

      function syncOverlayHistory() {
        if (handlingPopstate) return;
        const anyOpen = hasAnyOverlayOpen();
        if (anyOpen && !overlayHistoryPushed) {
          overlayHistoryPushed = true;
          try {
            window.history.pushState({ rkllmOverlay: true }, "");
          } catch (_) {
            overlayHistoryPushed = false;
          }
        } else if (!anyOpen && overlayHistoryPushed) {
          overlayHistoryPushed = false;
          if (window.history && window.history.state && window.history.state.rkllmOverlay) {
            ignoringNextPopstate = true;
            try {
              window.history.back();
            } catch (_) {
              ignoringNextPopstate = false;
            }
          }
        }
      }

      window.addEventListener("popstate", () => {
        if (ignoringNextPopstate) {
          ignoringNextPopstate = false;
          return;
        }
        if (hasAnyOverlayOpen()) {
          handlingPopstate = true;
          overlayHistoryPushed = false;
          closeTopOverlay();
          requestAnimationFrame(() => {
            requestAnimationFrame(() => {
              handlingPopstate = false;
              if (hasAnyOverlayOpen() && !overlayHistoryPushed) {
                overlayHistoryPushed = true;
                try {
                  window.history.pushState({ rkllmOverlay: true }, "");
                } catch (_) {
                  overlayHistoryPushed = false;
                }
              }
            });
          });
        } else {
          overlayHistoryPushed = false;
        }
      });

      const rootEl = document.getElementById("elm-root");
      if (rootEl && typeof MutationObserver !== "undefined") {
        const drawerObserver = new MutationObserver(() => {
          if (overlayCheckRaf === null) {
            overlayCheckRaf = requestAnimationFrame(() => {
              overlayCheckRaf = null;
              syncOverlayHistory();
            });
          }
          const sidebar = document.getElementById("sidebar-drawer");
          if (!sidebar) return;
          const isOpen = sidebar.classList.contains("open");
          if (isOpen && !wasSidebarOpen) {
            wasSidebarOpen = true;
            const closeBtn = sidebar.querySelector('button[data-drawer-close]');
            if (closeBtn) closeBtn.focus();
          } else if (!isOpen && wasSidebarOpen) {
            wasSidebarOpen = false;
            if (sidebar.contains(document.activeElement)) {
              const menuBtn = document.querySelector(".menu-btn");
              if (menuBtn) menuBtn.focus();
            }
          }
        });
        drawerObserver.observe(rootEl, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
      }

      document.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape") {
          if (closeTopOverlay()) {
            ev.preventDefault();
            return;
          }
          const editMsgCancel = document.querySelector('button[data-edit-msg-cancel]');
          if (editMsgCancel) {
            ev.preventDefault();
            editMsgCancel.click();
            return;
          }
        }

        if (ev.key === "ArrowLeft" || ev.key === "ArrowRight" || ev.key === "ArrowUp" || ev.key === "ArrowDown") {
          const target = ev.target;
          if (!target || !target.getAttribute) return;
          const role = target.getAttribute("role");
          if (role === "tab" && (ev.key === "ArrowLeft" || ev.key === "ArrowRight")) {
            const tablist = target.closest('[role="tablist"]');
            if (!tablist) return;
            const tabs = Array.from(tablist.querySelectorAll('[role="tab"]:not(:disabled)'));
            const idx = tabs.indexOf(target);
            if (idx < 0 || tabs.length < 2) return;
            ev.preventDefault();
            const next = tabs[(idx + (ev.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
            next.focus();
            next.click();
          } else if (role === "radio") {
            const group = target.closest('[role="radiogroup"]');
            if (!group) return;
            const radios = Array.from(group.querySelectorAll('[role="radio"]:not(:disabled)'));
            const idx = radios.indexOf(target);
            if (idx < 0 || radios.length < 2) return;
            ev.preventDefault();
            const delta = (ev.key === "ArrowRight" || ev.key === "ArrowDown") ? 1 : -1;
            const next = radios[(idx + delta + radios.length) % radios.length];
            next.focus();
            next.click();
          }
        }
      });

      if ("serviceWorker" in navigator) {
        window.addEventListener("load", () => {
          navigator.serviceWorker.register("/sw.js").catch(() => {});
        });
      }

      // --- Offline-Resilient Server-Side Batch Queue Bridge ---
      const activeBatchStreams = new Map(); // batchId -> AbortController

      function emitBatchEvent(payload) {
        if (app.ports.onBatchEvent) {
          app.ports.onBatchEvent.send(payload);
        }
      }

      function stopBatchSse(batchId) {
        if (batchId) {
          const ctrl = activeBatchStreams.get(batchId);
          if (ctrl) {
            try { ctrl.abort(); } catch (_) {}
            activeBatchStreams.delete(batchId);
          }
          return;
        }
        for (const ctrl of activeBatchStreams.values()) {
          try { ctrl.abort(); } catch (_) {}
        }
        activeBatchStreams.clear();
      }

      async function fetchBatchDetailAndNotify(batchId, apiKey) {
        const resp = await fetchWithHarnessAuth(
          "/v1/batches/" + encodeURIComponent(batchId),
          { cache: "no-store" },
          apiKey
        );
        if (!resp.ok) {
          if (resp.status === 404) {
            emitBatchEvent({ type: "batch_missing", batchId });
            return null;
          }
          const text = await resp.text().catch(() => "");
          throw new Error(text || ("HTTP " + resp.status));
        }
        const detail = await resp.json();
        emitBatchEvent({ type: "detail_loaded", batch: detail });
        return detail;
      }

      async function subscribeBatchSse(batchId, apiKey) {
        if (!batchId) return;
        stopBatchSse(batchId);
        const ctrl = new AbortController();
        activeBatchStreams.set(batchId, ctrl);
        try {
          const resp = await fetchWithHarnessAuth(
            "/v1/batches/" + encodeURIComponent(batchId) + "/events",
            { signal: ctrl.signal, cache: "no-store" },
            apiKey
          );
          if (!resp.ok || !resp.body) {
            activeBatchStreams.delete(batchId);
            return;
          }
          const reader = resp.body.getReader();
          const decoder = new TextDecoder();
          let buf = "";
          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buf += decoder.decode(value, { stream: true });
            let idx;
            while ((idx = buf.indexOf("\n\n")) !== -1) {
              const block = buf.slice(0, idx);
              buf = buf.slice(idx + 2);
              const dataLines = [];
              for (const line of block.split(/\r?\n/)) {
                if (line.startsWith("data:")) {
                  dataLines.push(line.slice(5).trim());
                }
              }
              if (!dataLines.length) continue;
              const rawData = dataLines.join("\n");
              if (rawData === "[DONE]") {
                activeBatchStreams.delete(batchId);
                return;
              }
              let evt = null;
              try { evt = JSON.parse(rawData); } catch (_) {}
              if (!evt) continue;
              if (evt.type === "snapshot" && evt.batch) {
                emitBatchEvent({ type: "detail_loaded", batch: evt.batch });
              } else if (evt.type === "batch_deleted") {
                emitBatchEvent({ type: "batch_deleted", batchId: evt.batch_id || batchId });
                stopBatchSse(batchId);
                return;
              } else if (evt.type !== "heartbeat") {
                fetchBatchDetailAndNotify(batchId, apiKey).catch(() => {});
              }
            }
          }
        } catch (err) {
          if (err && err.name === "AbortError") return;
          warn("batch SSE ended", batchId, err);
        } finally {
          if (activeBatchStreams.get(batchId) === ctrl) {
            activeBatchStreams.delete(batchId);
          }
        }
      }

      if (app.ports.batchAction) {
        app.ports.batchAction.subscribe(async (req) => {
          if (!req || !req.action) return;
          const apiKey = typeof req.apiKey === "string" ? req.apiKey : "";
          try {
            if (req.action === "unsubscribe") {
              stopBatchSse(req.batchId || "");
              return;
            }
            if (req.action === "list") {
              const resp = await fetchWithHarnessAuth("/v1/batches", { cache: "no-store" }, apiKey);
              if (!resp.ok) {
                const e = new Error("Failed to load batches (HTTP " + resp.status + ")");
                e.errorCode = "list_failed";
                e.httpStatus = resp.status;
                throw e;
              }
              const data = await resp.json();
              emitBatchEvent({ type: "list_loaded", batches: Array.isArray(data.data) ? data.data : [] });
              return;
            }
            if (req.action === "get") {
              const detail = await fetchBatchDetailAndNotify(req.batchId, apiKey);
              if (detail && detail.status && !["completed", "failed", "cancelled"].includes(detail.status)) {
                subscribeBatchSse(req.batchId, apiKey);
              }
              return;
            }
            if (req.action === "create_and_start") {
              const isUrlMode = req.preset === "url_digest";
              const fileIds = Array.isArray(req.fileIds) ? req.fileIds : [];
              const filesToUpload = [];
              if (!isUrlMode) {
                for (const fid of fileIds) {
                  const entry = stagedRawFiles.get(fid);
                  if (entry && entry.file) filesToUpload.push({ id: fid, file: entry.file });
                }
                if (!filesToUpload.length) {
                  throw new Error("No staged files available to upload.");
                }
              }
              const createResp = await fetchWithHarnessAuth(
                "/v1/batches",
                {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    preset: req.preset,
                    model: req.model || undefined,
                    title: req.title || undefined,
                    language: req.language || "en",
                    prompt: req.prompt || undefined,
                    schema_fields: Array.isArray(req.schemaFields) ? req.schemaFields : [],
                    reduce_prompt: req.reducePrompt || undefined,
                    ttl_hours: req.ttlHours || undefined,
                    delete_inputs_on_complete: Boolean(req.deleteInputsOnComplete)
                  })
                },
                apiKey
              );
              if (!createResp.ok) {
                const errText = await createResp.text().catch(() => "");
                throw new Error(errText || ("HTTP " + createResp.status));
              }
              const created = await createResp.json();
              const batchId = created.batch_id;
              const itemsToUpload = isUrlMode ? (req.urls || []) : filesToUpload;
              const total = itemsToUpload.length;
              for (let i = 0; i < total; i++) {
                const clientItemId = "item-" + (i + 1);
                let upResp;
                if (isUrlMode) {
                  upResp = await fetchWithHarnessAuth(
                    "/v1/batches/" + encodeURIComponent(batchId) + "/items",
                    {
                      method: "POST",
                      headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ url: itemsToUpload[i], client_item_id: clientItemId })
                    },
                    apiKey
                  );
                } else {
                  const fd = new FormData();
                  fd.append("file", itemsToUpload[i].file, itemsToUpload[i].file.name);
                  fd.append("client_item_id", clientItemId);
                  upResp = await fetchWithHarnessAuth(
                    "/v1/batches/" + encodeURIComponent(batchId) + "/items",
                    { method: "POST", body: fd },
                    apiKey
                  );
                }
                if (!upResp.ok) {
                  const errText = await upResp.text().catch(() => "");
                  const detail = errText || ("HTTP " + upResp.status);
                  const e = new Error("Upload failed on item " + (i + 1) + ": " + detail);
                  e.errorCode = "upload_failed";
                  e.itemIndex = i + 1;
                  e.detail = detail;
                  throw e;
                }
                emitBatchEvent({ type: "upload_progress", done: i + 1, total });
              }
              const startResp = await fetchWithHarnessAuth(
                "/v1/batches/" + encodeURIComponent(batchId) + "/start",
                { method: "POST" },
                apiKey
              );
              if (!startResp.ok) {
                const errText = await startResp.text().catch(() => "");
                const detail = errText || ("HTTP " + startResp.status);
                const e = new Error("Failed to start batch: " + detail);
                e.errorCode = "start_failed";
                e.detail = detail;
                throw e;
              }
              for (const item of filesToUpload) {
                stagedRawFiles.delete(item.id);
              }
              const detail = await fetchBatchDetailAndNotify(batchId, apiKey);
              emitBatchEvent({
                type: "batch_started",
                convId: req.convId || "",
                promptText: req.prompt || "",
                fileNames: isUrlMode ? (req.urls || []) : filesToUpload.map((x) => x.file.name),
                batch: detail
              });
              subscribeBatchSse(batchId, apiKey);
              setTimeout(autoResizeComposer, 0);
              return;
            }
            if (req.action === "pause" || req.action === "resume" || req.action === "cancel" || req.action === "retry-failed") {
              const resp = await fetchWithHarnessAuth(
                "/v1/batches/" + encodeURIComponent(req.batchId) + "/" + req.action,
                { method: "POST" },
                apiKey
              );
              if (!resp.ok) {
                const errText = await resp.text().catch(() => "");
                throw new Error(errText || ("HTTP " + resp.status));
              }
              const detail = await fetchBatchDetailAndNotify(req.batchId, apiKey);
              if (req.action === "resume" || req.action === "retry-failed") {
                subscribeBatchSse(req.batchId, apiKey);
              } else if (detail && ["completed", "failed", "cancelled"].includes(detail.status)) {
                stopBatchSse(req.batchId);
              }
              return;
            }
            if (req.action === "delete") {
              stopBatchSse(req.batchId);
              const resp = await fetchWithHarnessAuth(
                "/v1/batches/" + encodeURIComponent(req.batchId),
                { method: "DELETE" },
                apiKey
              );
              if (!resp.ok) {
                const errText = await resp.text().catch(() => "");
                throw new Error(errText || ("HTTP " + resp.status));
              }
              emitBatchEvent({ type: "batch_deleted", batchId: req.batchId });
              return;
            }
            if (req.action === "download_item_metadata") {
              const resp = await fetchWithHarnessAuth(
                "/v1/batches/" + encodeURIComponent(req.batchId) + "/items/" + encodeURIComponent(req.itemId) + "/with-metadata",
                { cache: "no-store" },
                apiKey
              );
              if (!resp.ok) {
                const errData = await resp.json().catch(() => null);
                const msg = (errData && errData.error && errData.error.message) || ("HTTP " + resp.status);
                throw new Error(msg);
              }
              const blob = await resp.blob();
              const dlName = parseContentDispositionFilename(
                resp.headers.get("content-disposition"),
                req.filename || (req.itemId + ".jpg")
              );
              triggerBlobDownload(blob, dlName);
              emitBatchEvent({ type: "export_done", filename: dlName });
              return;
            }
            if (req.action === "download_item_input") {
              const resp = await fetchWithHarnessAuth(
                "/v1/batches/" + encodeURIComponent(req.batchId) + "/items/" + encodeURIComponent(req.itemId) + "/input",
                { cache: "no-store" },
                apiKey
              );
              if (!resp.ok) {
                const errData = await resp.json().catch(() => null);
                const msg = (errData && errData.error && errData.error.message) || ("HTTP " + resp.status);
                throw new Error(msg);
              }
              const blob = await resp.blob();
              const dlName = parseContentDispositionFilename(
                resp.headers.get("content-disposition"),
                req.filename || (req.itemId + ".bin")
              );
              triggerBlobDownload(blob, dlName);
              emitBatchEvent({ type: "export_done", filename: dlName });
              return;
            }
            if (req.action === "download_item_audio") {
              const resp = await fetchWithHarnessAuth(
                "/v1/batches/" + encodeURIComponent(req.batchId) + "/items/" + encodeURIComponent(req.itemId) + "/audio",
                { cache: "no-store" },
                apiKey
              );
              if (!resp.ok) {
                const errData = await resp.json().catch(() => null);
                const msg = (errData && errData.error && errData.error.message) || ("HTTP " + resp.status);
                throw new Error(msg);
              }
              const blob = await resp.blob();
              const dlName = parseContentDispositionFilename(
                resp.headers.get("content-disposition"),
                (req.filename ? req.filename.replace(/\.[^.]+$/, "") : req.itemId) + ".ogg"
              );
              triggerBlobDownload(blob, dlName);
              emitBatchEvent({ type: "export_done", filename: dlName });
              return;
            }
            if (req.action === "export") {
              const fmt = req.format || "json";
              const resp = await fetchWithHarnessAuth(
                "/v1/batches/" + encodeURIComponent(req.batchId) + "/export?format=" + encodeURIComponent(fmt),
                { cache: "no-store" },
                apiKey
              );
              if (!resp.ok) {
                const errData = await resp.json().catch(() => null);
                const msg = (errData && errData.error && errData.error.message) || ("HTTP " + resp.status);
                throw new Error(msg);
              }
              const blob = await resp.blob();
              const suffixMap = {
                json: ".json",
                jsonl: ".jsonl",
                csv: ".csv",
                markdown: ".md",
                "xmp-zip": "-xmp.zip",
                "images-zip": "-images.zip",
                "audio-zip": "-audio.zip"
              };
              const fallbackName = req.batchId + (suffixMap[fmt] || ".dat");
              const filename = parseContentDispositionFilename(resp.headers.get("content-disposition"), fallbackName);
              triggerBlobDownload(blob, filename);
              emitBatchEvent({ type: "export_done", filename });
              return;
            }
          } catch (err) {
            logErr("batchAction error", req.action, err);
            emitBatchEvent({
              type: "error",
              code: (err && err.errorCode) ? err.errorCode : "",
              status: (err && typeof err.httpStatus === "number") ? err.httpStatus : 0,
              index: (err && typeof err.itemIndex === "number") ? err.itemIndex : 0,
              detail: (err && typeof err.detail === "string") ? err.detail : "",
              message: (err && err.message) ? err.message : String(err)
            });
          }
        });
      }

      // --- Chat Voice / Audio ASR Input Bridge (click-toggle + press-and-hold Push-to-Talk) ---
      const chatAudioInput = document.getElementById("chat-audio-input");
      let activeMediaRecorder = null;
      let activeMediaStream = null;
      let recordedAudioChunks = [];
      let activeAudioApiKey = "";
      let activeAudioAutoSubmit = false;
      let audioStartPending = false;
      let audioStopRequested = false;
      let pttHolding = false;

      function emitAudioEvent(payload) {
        if (app.ports.onAudioEvent) {
          app.ports.onAudioEvent.send(payload);
        }
      }

      function stopActiveMicStream() {
        if (activeMediaStream) {
          for (const track of activeMediaStream.getTracks()) {
            try { track.stop(); } catch (_) {}
          }
          activeMediaStream = null;
        }
      }

      async function encodeBlobToWav16k(blob) {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return null;
        const arrBuf = await blob.arrayBuffer();
        const ctx = new AudioCtx();
        try {
          const decoded = await ctx.decodeAudioData(arrBuf.slice(0));
          const targetRate = 16000;
          const length = Math.max(1, Math.ceil(decoded.duration * targetRate));
          const offline = new OfflineAudioContext(1, length, targetRate);
          const src = offline.createBufferSource();
          src.buffer = decoded;
          src.connect(offline.destination);
          src.start(0);
          const rendered = await offline.startRendering();
          const ch = rendered.getChannelData(0);
          const dataBytes = ch.length * 2;
          const buf = new ArrayBuffer(44 + dataBytes);
          const view = new DataView(buf);
          const writeStr = (off, s) => { for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i)); };
          writeStr(0, "RIFF");
          view.setUint32(4, 36 + dataBytes, true);
          writeStr(8, "WAVE");
          writeStr(12, "fmt ");
          view.setUint32(16, 16, true);
          view.setUint16(20, 1, true);
          view.setUint16(22, 1, true);
          view.setUint32(24, targetRate, true);
          view.setUint32(28, targetRate * 2, true);
          view.setUint16(32, 2, true);
          view.setUint16(34, 16, true);
          writeStr(36, "data");
          view.setUint32(40, dataBytes, true);
          let off = 44;
          for (let i = 0; i < ch.length; i++) {
            const s = Math.max(-1, Math.min(1, ch[i]));
            view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
            off += 2;
          }
          return new Blob([buf], { type: "audio/wav" });
        } catch (_) {
          return null;
        } finally {
          try { await ctx.close(); } catch (_) {}
        }
      }

      async function transcribeAudioBlob(blob, filename, apiKey, autoSubmit) {
        emitAudioEvent({ type: "transcribing" });
        try {
          let uploadBlob = blob;
          let uploadName = filename || "voice.webm";
          // Convert browser recordings to universal 16 kHz PCM WAV when possible so Mind2 needs no ffmpeg
          const wavBlob = await encodeBlobToWav16k(blob);
          if (wavBlob) {
            uploadBlob = wavBlob;
            uploadName = uploadName.replace(/\.[^.]+$/, "") + ".wav";
          }
          const fd = new FormData();
          fd.append("file", uploadBlob, uploadName);
          fd.append("response_format", "json");
          const resp = await fetchWithHarnessAuth(
            "/v1/audio/transcriptions",
            { method: "POST", body: fd },
            apiKey
          );
          if (!resp.ok) {
            const errText = await resp.text().catch(() => "");
            throw new Error(errText || ("HTTP " + resp.status));
          }
          const data = await resp.json();
          const text = typeof data.text === "string" ? data.text : "";
          emitAudioEvent({ type: "transcript", text, autoSubmit: Boolean(autoSubmit) });
          scheduleAutoResizeComposer();
        } catch (err) {
          logErr("chat audio transcription failed", err);
          emitAudioEvent({
            type: "error",
            message: (err && err.message) ? err.message : String(err)
          });
        }
      }

      async function startMicRecording(apiKey, autoSubmit) {
        if (audioStartPending || (activeMediaRecorder && activeMediaRecorder.state !== "inactive")) {
          return;
        }
        activeAudioApiKey = typeof apiKey === "string" ? apiKey : "";
        activeAudioAutoSubmit = Boolean(autoSubmit);
        audioStopRequested = false;

        const canRecord = Boolean(
          navigator.mediaDevices &&
          typeof navigator.mediaDevices.getUserMedia === "function" &&
          typeof MediaRecorder !== "undefined"
        );
        if (!canRecord) {
          pttHolding = false;
          if (chatAudioInput) chatAudioInput.click();
          else emitAudioEvent({ type: "error", code: "mic_requires_https", message: "Microphone recording requires HTTPS (Secure Context)." });
          return;
        }
        audioStartPending = true;
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          audioStartPending = false;
          if (audioStopRequested) {
            for (const track of stream.getTracks()) {
              try { track.stop(); } catch (_) {}
            }
            audioStopRequested = false;
            emitAudioEvent({ type: "cancelled" });
            return;
          }
          activeMediaStream = stream;
          recordedAudioChunks = [];
          const rec = new MediaRecorder(stream);
          activeMediaRecorder = rec;
          const submitOnStop = activeAudioAutoSubmit;
          const keyOnStop = activeAudioApiKey;
          rec.ondataavailable = (ev) => {
            if (ev.data && ev.data.size > 0) recordedAudioChunks.push(ev.data);
          };
          rec.onstop = async () => {
            const mime = rec.mimeType || "audio/webm";
            const chunks = recordedAudioChunks;
            recordedAudioChunks = [];
            activeMediaRecorder = null;
            stopActiveMicStream();
            if (!chunks.length) {
              emitAudioEvent({ type: "cancelled" });
              return;
            }
            const blob = new Blob(chunks, { type: mime });
            await transcribeAudioBlob(blob, "voice.webm", keyOnStop, submitOnStop);
          };
          rec.start();
          triggerHaptic(12);
          emitAudioEvent({ type: "recording", autoSubmit: submitOnStop });
        } catch (err) {
          audioStartPending = false;
          audioStopRequested = false;
          pttHolding = false;
          stopActiveMicStream();
          warn("microphone unavailable, falling back to audio file picker", err);
          if (chatAudioInput) {
            chatAudioInput.click();
          } else {
            emitAudioEvent({
              type: "error",
              code: (err && err.message) ? "" : "mic_permission_denied",
              message: (err && err.message) ? err.message : "Microphone permission denied."
            });
          }
        }
      }

      function stopMicRecording() {
        if (audioStartPending) {
          audioStopRequested = true;
          return;
        }
        if (activeMediaRecorder && activeMediaRecorder.state !== "inactive") {
          try { activeMediaRecorder.stop(); } catch (_) {}
        } else {
          stopActiveMicStream();
          emitAudioEvent({ type: "cancelled" });
        }
      }

      function releasePttHold() {
        if (!pttHolding) return;
        pttHolding = false;
        triggerHaptic(8);
        window.removeEventListener("pointerup", releasePttHold);
        window.removeEventListener("pointercancel", releasePttHold);
        stopMicRecording();
      }

      document.addEventListener("pointerdown", (ev) => {
        const btn = ev.target && ev.target.closest ? ev.target.closest('[data-ptt="true"]') : null;
        if (!btn || btn.disabled) return;
        if (ev.pointerType === "mouse" && ev.button !== 0) return;
        ev.preventDefault();
        pttHolding = true;
        window.addEventListener("pointerup", releasePttHold);
        window.addEventListener("pointercancel", releasePttHold);
        startMicRecording(currentApiKey, true);
      });

      document.addEventListener("contextmenu", (ev) => {
        const btn = ev.target && ev.target.closest ? ev.target.closest('[data-ptt="true"]') : null;
        if (btn) ev.preventDefault();
      });

      document.addEventListener("keydown", (ev) => {
        if (ev.repeat || (ev.key !== " " && ev.key !== "Enter")) return;
        const btn = ev.target && ev.target.closest ? ev.target.closest('[data-ptt="true"]') : null;
        if (!btn || btn.disabled) return;
        ev.preventDefault();
        if (!pttHolding) {
          pttHolding = true;
          startMicRecording(currentApiKey, true);
        }
      });

      document.addEventListener("keyup", (ev) => {
        if (ev.key !== " " && ev.key !== "Enter") return;
        const btn = ev.target && ev.target.closest ? ev.target.closest('[data-ptt="true"]') : null;
        if (btn && pttHolding) {
          ev.preventDefault();
          releasePttHold();
        }
      });

      if (chatAudioInput) {
        chatAudioInput.addEventListener("change", async () => {
          const files = Array.from(chatAudioInput.files || []);
          chatAudioInput.value = "";
          if (!files.length) {
            emitAudioEvent({ type: "cancelled" });
            return;
          }
          await transcribeAudioBlob(files[0], files[0].name, activeAudioApiKey, activeAudioAutoSubmit);
        });
      }

      let activeSpeakAudio = null;
      let activeSpeakUrl = "";
      let activeSpeakAbort = null;
      const radioBlobUrls = new Map();

      function stopActiveSpeech(emitEnded) {
        if (activeSpeakAbort) {
          try { activeSpeakAbort.abort(); } catch (_) {}
          activeSpeakAbort = null;
        }
        if (activeSpeakAudio) {
          try {
            activeSpeakAudio.onended = null;
            activeSpeakAudio.onerror = null;
            activeSpeakAudio.pause();
            activeSpeakAudio.src = "";
          } catch (_) {}
          activeSpeakAudio = null;
        }
        if (activeSpeakUrl) {
          try { URL.revokeObjectURL(activeSpeakUrl); } catch (_) {}
          activeSpeakUrl = "";
        }
        if (emitEnded) {
          emitAudioEvent({ type: "speak_ended" });
        }
      }

      if (app.ports.audioAction) {
        app.ports.audioAction.subscribe(async (req) => {
          if (!req || !req.action) return;
          if (req.action === "stop") {
            stopMicRecording();
            return;
          }
          if (req.action === "start") {
            await startMicRecording(req.apiKey || currentApiKey, false);
            return;
          }
          if (req.action === "stop_speak") {
            stopActiveSpeech(true);
            return;
          }
          if (req.action === "speak") {
            stopActiveSpeech(false);
            const ctrl = new AbortController();
            activeSpeakAbort = ctrl;
            try {
              const payload = {
                input: String(req.text || ""),
                response_format: "wav",
                strip_reasoning: true
              };
              if (req.language && req.language !== "auto") {
                payload.language = String(req.language);
              }
              const resp = await fetchWithHarnessAuth(
                "/v1/audio/speech",
                {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify(payload),
                  signal: ctrl.signal
                },
                req.apiKey || currentApiKey
              );
              if (!resp.ok) {
                const errData = await resp.json().catch(() => null);
                const msg = (errData && errData.error && errData.error.message) || ("HTTP " + resp.status);
                throw new Error(msg);
              }
              const blob = await resp.blob();
              if (ctrl.signal.aborted) return;
              const objUrl = URL.createObjectURL(blob);
              activeSpeakUrl = objUrl;
              const audioEl = new Audio(objUrl);
              activeSpeakAudio = audioEl;
              audioEl.onended = () => stopActiveSpeech(true);
              audioEl.onerror = () => stopActiveSpeech(true);
              await audioEl.play();
              emitAudioEvent({ type: "speak_started", messageId: req.messageId });
            } catch (err) {
              if (ctrl.signal.aborted) return;
              stopActiveSpeech(false);
              emitAudioEvent({
                type: "speak_error",
                messageId: req.messageId,
                message: (err && err.message) ? err.message : String(err)
              });
            } finally {
              if (activeSpeakAbort === ctrl) activeSpeakAbort = null;
            }
            return;
          }
          if (req.action === "radio") {
            try {
              const srcText = String(req.text || "");
              const fmt = req.format || "ogg";
              const payload = {
                input: srcText,
                preset: req.preset || "am_night",
                response_format: fmt,
                use_llm_rewrite: true,
                background: srcText.length > 3000
              };
              if (req.language && req.language !== "auto") {
                payload.language = String(req.language);
              }
              let resp = await fetchWithHarnessAuth(
                "/v1/audio/radio",
                {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify(payload)
                },
                req.apiKey || currentApiKey
              );
              let title = "AM Broadcast";
              if (resp.status === 202) {
                const jobInfo = await resp.json();
                const jobId = jobInfo.job_id;
                if (jobInfo.title) title = String(jobInfo.title);
                const deadline = Date.now() + 600000;
                while (true) {
                  if (Date.now() > deadline) {
                    throw new Error("Timed out waiting for radio broadcast.");
                  }
                  await new Promise((r) => setTimeout(r, 1500));
                  const stResp = await fetchWithHarnessAuth(
                    "/v1/audio/radio/jobs/" + encodeURIComponent(jobId),
                    { cache: "no-store" },
                    req.apiKey || currentApiKey
                  );
                  if (!stResp.ok) {
                    throw new Error("Radio job poll failed: HTTP " + stResp.status);
                  }
                  const st = await stResp.json();
                  if (st.title) title = String(st.title);
                  if (st.status === "completed") break;
                  if (st.status === "failed" || st.status === "cancelled") {
                    throw new Error(st.error || ("Radio job " + st.status));
                  }
                }
                resp = await fetchWithHarnessAuth(
                  "/v1/audio/radio/jobs/" + encodeURIComponent(jobId) + "/audio",
                  { cache: "no-store" },
                  req.apiKey || currentApiKey
                );
              }
              if (!resp.ok) {
                const errData = await resp.json().catch(() => null);
                const msg = (errData && errData.error && errData.error.message) || ("HTTP " + resp.status);
                throw new Error(msg);
              }
              const cdTitle = parseContentDispositionFilename(resp.headers.get("content-disposition"), "");
              if (cdTitle && title === "AM Broadcast") {
                title = cdTitle.replace(/\.[^.]+$/, "");
              }
              const blob = await resp.blob();
              const prevUrl = radioBlobUrls.get(req.messageId);
              if (prevUrl) {
                try { URL.revokeObjectURL(prevUrl); } catch (_) {}
              }
              const objUrl = URL.createObjectURL(blob);
              radioBlobUrls.set(req.messageId, objUrl);
              emitAudioEvent({
                type: "radio_ready",
                messageId: req.messageId,
                url: objUrl,
                format: fmt,
                title
              });
            } catch (err) {
              emitAudioEvent({
                type: "radio_error",
                messageId: req.messageId,
                message: (err && err.message) ? err.message : String(err)
              });
            }
          }
        });
      }
    })();
