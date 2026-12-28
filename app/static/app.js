// AuthData 前端：开始页、流式交互、数据流水线状态与数据洞察抽屉
(() => {
  "use strict";

  // —— DOM 引用 ——
  const welcomeEl = document.getElementById("empty");
  const conversationEl = document.getElementById("conversation");
  const messagesEl = document.getElementById("messages");
  const inputEl = document.getElementById("input");
  const inputShellEl = document.getElementById("inputShell");
  const sendEl = document.getElementById("send");
  const titlebarEl = document.getElementById("titlebar");
  const winActionsEl = document.getElementById("winActions");
  const newChatEl = document.getElementById("newChat");
  const heroUploadBtn = document.getElementById("heroUpload");
  const openChartsBtn = document.getElementById("openCharts");
  const readyCountEl = document.getElementById("readyCount");
  const recentEl = document.getElementById("recent");
  const recentListEl = document.getElementById("recentList");
  const recentAllEl = document.getElementById("recentAll");
  const uploadBtn = document.getElementById("upload");
  const fileInput = document.getElementById("file");
  const domainsEl = document.getElementById("domains");
  const domainTipEl = document.getElementById("domainTip");
  const chartsTabEl = document.getElementById("chartsTab");
  const chartsTabCountEl = document.getElementById("chartsTabCount");
  const drawerEl = document.getElementById("drawer");
  const drawerBackdropEl = document.getElementById("drawerBackdrop");
  const drawerCloseEl = document.getElementById("drawerClose");
  const drawerDatasetsEl = document.getElementById("drawerDatasets");
  const previewPaneEl = document.getElementById("previewPane");
  const chartsPaneEl = document.getElementById("chartsPane");
  const eventsPaneEl = document.getElementById("eventsPane");
  const memoryPaneEl = document.getElementById("memoryPane");
  const viewTabsEl = document.getElementById("viewTabs");
  const chartMetaEl = document.getElementById("chartMeta");
  const clusterStatusEl = document.getElementById("clusterStatus");
  const clusterTextEl = document.getElementById("clusterText");
  const dropOverlayEl = document.getElementById("dropOverlay");
  const toastEl = document.getElementById("toast");
  const sessionListEl = document.getElementById("sessionList");
  const sidebarNewEl = document.getElementById("sidebarNew");
  const sidebarToggleEl = document.getElementById("sidebarToggle");
  const chatDatasetEl = document.getElementById("chatDataset");

  // —— 小工具：所有动态文本都走 textContent，避免把文件名当 HTML 执行 ——
  const make = (tag, className = "", text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const ICONS = {
    file: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5"/></svg>',
    fileUp: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5M12 18v-6m-3 3 3-3 3 3"/></svg>',
    chart: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 19V9M9 19V5M14 19v-7M19 19V8"/></svg>',
    arrow: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
    refresh: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8 8 0 0 0-14.9-3M4 4v4h4M4 13a8 8 0 0 0 14.9 3M20 20v-4h-4"/></svg>',
    alert: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 8v5M12 16.5h.01"/><path d="M10.3 4.8 3.2 17.2A2 2 0 0 0 4.9 20h14.2a2 2 0 0 0 1.7-2.8L13.7 4.8a2 2 0 0 0-3.4 0z"/></svg>',
    database: '<svg viewBox="0 0 24 24" aria-hidden="true"><ellipse cx="12" cy="5" rx="7" ry="3"/><path d="M5 5v7c0 1.7 3.1 3 7 3s7-1.3 7-3V5M5 12v7c0 1.7 3.1 3 7 3s7-1.3 7-3v-7"/></svg>',
    emptyChart: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 19V9M9 19V5M14 19v-7M19 19V8"/></svg>',
  };

  const formatNumber = (value) => {
    const number = Number(value);
    if (!Number.isFinite(number)) return String(value ?? "—");
    return new Intl.NumberFormat("zh-CN").format(number);
  };

  const formatSize = (bytes) => {
    const value = Number(bytes) || 0;
    const kb = value / 1024;
    if (kb < 1) return "<1 KB";
    if (kb >= 1024) return `${(kb / 1024).toFixed(1)} MB`;
    return `${kb.toFixed(kb >= 100 ? 0 : 1)} KB`;
  };

  const errorText = (error) => (error && error.message) || String(error || "未知错误");

  let toastTimer = 0;
  function showToast(message) {
    window.clearTimeout(toastTimer);
    toastEl.textContent = message;
    toastEl.classList.add("show");
    toastTimer = window.setTimeout(() => toastEl.classList.remove("show"), 2800);
  }

  // —— 自绘窗口按钮（仅在 pywebview 桌面窗口里出现） ——
  const ICON_MAX = '<svg viewBox="0 0 12 12" aria-hidden="true"><rect x="2.2" y="2.2" width="7.6" height="7.6" rx="1" /></svg>';
  const ICON_RESTORE = '<svg viewBox="0 0 12 12" aria-hidden="true"><rect x="2" y="3.4" width="6.6" height="6.6" rx="1" /><path d="M4 3.4V2.6a.6.6 0 0 1 .6-.6h5.2a.6.6 0 0 1 .6.6v5.2a.6.6 0 0 1-.6.6H9" /></svg>';

  function syncMaxButton(isMax) {
    const btn = winActionsEl.querySelector('[data-act="max"]');
    if (!btn) return;
    btn.innerHTML = isMax ? ICON_RESTORE : ICON_MAX;
    btn.title = isMax ? "还原" : "最大化";
    btn.setAttribute("aria-label", isMax ? "还原" : "最大化");
  }

  // 桌面端把窗口最大化/还原的真实状态推回来，保证按钮图标对得上
  window.__authdataSyncMax = syncMaxButton;

  function bindDesktopShell() {
    if (document.body.classList.contains("desktop")) return;
    document.body.classList.add("desktop");

    const stopDrag = (event) => event.stopPropagation();
    winActionsEl.addEventListener("mousedown", stopDrag);
    newChatEl.addEventListener("mousedown", stopDrag);

    winActionsEl.addEventListener("click", async (event) => {
      const btn = event.target.closest(".win-btn");
      if (!btn || !window.pywebview || !window.pywebview.api) return;
      const act = btn.dataset.act;
      if (act === "min") window.pywebview.api.minimize();
      else if (act === "max") syncMaxButton(await window.pywebview.api.toggle_max());
      else if (act === "close") window.pywebview.api.close();
    });

    titlebarEl.addEventListener("dblclick", async (event) => {
      if (event.target.closest(".win-actions") || event.target.closest(".new-chat-btn")) return;
      if (!window.pywebview || !window.pywebview.api) return;
      syncMaxButton(await window.pywebview.api.toggle_max());
    });
  }

  if (window.pywebview && window.pywebview.api) bindDesktopShell();
  else window.addEventListener("pywebviewready", bindDesktopShell);

  // —— 对话记录：智能体式会话，存 localStorage；数据集本身仍在全局「最近完成」 ——
  const SESSION_KEY = "authdata.sessions.v2";
  const CURRENT_SESSION_KEY = "authdata.currentSession.v2";
  let sessions = [];
  let currentSessionId = null;

  function loadSessions() {
    try {
      const raw = window.localStorage.getItem(SESSION_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      sessions = (Array.isArray(parsed) ? parsed : []).filter((s) => s && s.id && Array.isArray(s.messages));
    } catch (err) {
      sessions = [];
    }
    try {
      return window.localStorage.getItem(CURRENT_SESSION_KEY) || null;
    } catch (err) {
      return null;
    }
  }

  function saveSessions() {
    try {
      // 没说过话的空会话不落盘，避免列表里堆一堆「新对话」
      const kept = sessions.filter((s) => s.messages.length > 0 || s.id === currentSessionId);
      window.localStorage.setItem(SESSION_KEY, JSON.stringify(kept));
      if (currentSessionId) window.localStorage.setItem(CURRENT_SESSION_KEY, currentSessionId);
      else window.localStorage.removeItem(CURRENT_SESSION_KEY);
    } catch (err) {
      // 存储不可用（隐私模式等）时只影响持久化，不影响当次使用
    }
  }

  function currentSession() {
    return sessions.find((s) => s.id === currentSessionId) || null;
  }

  function ensureSession() {
    let session = currentSession();
    if (session) return session;
    session = {
      id: `s_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 6)}`,
      title: "新对话",
      createdAt: Date.now(),
      updatedAt: Date.now(),
      datasetId: "",
      messages: [],
      migrated: true, // 新会话从空开始，服务端自然同步，不需要迁移
    };
    sessions.unshift(session);
    currentSessionId = session.id;
    saveSessions();
    renderSessionList();
    return session;
  }

  function pushMessage(session, msg) {
    session.messages.push(msg);
    session.updatedAt = Date.now();
    if (session.title === "新对话") {
      if (msg.kind === "text" && msg.role === "user") session.title = msg.text.slice(0, 20);
      else if (msg.kind === "upload" && msg.files && msg.files.length) session.title = msg.files[0].name;
      else if (msg.kind === "process" && msg.name) session.title = msg.name;
    }
    saveSessions();
    renderSessionList();
  }

  function formatSessionTime(ts) {
    const date = new Date(ts);
    const now = new Date();
    const sameDay = date.toDateString() === now.toDateString();
    const hhmm = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
    return sameDay ? hhmm : `${date.getMonth() + 1}-${date.getDate()} ${hhmm}`;
  }

  function renderSessionList() {
    if (!sessionListEl) return;
    sessionListEl.replaceChildren();
    const visible = sessions
      .filter((s) => s.messages.length > 0 || s.id === currentSessionId)
      .sort((a, b) => b.updatedAt - a.updatedAt);
    if (!visible.length) {
      sessionListEl.appendChild(make("div", "session-empty", "还没有对话\n发消息或上传文件即可开始"));
      return;
    }
    visible.forEach((session) => {
      const item = make("div", `session-item${session.id === currentSessionId ? " active" : ""}`);
      item.dataset.id = session.id;
      const open = make("button", "session-open");
      open.type = "button";
      open.title = session.title;
      open.append(
        make("span", "session-item-title", session.title),
        make("span", "session-item-time", formatSessionTime(session.updatedAt)),
      );
      const del = make("button", "session-del", "×");
      del.type = "button";
      del.dataset.del = session.id;
      del.title = "删除这条对话";
      del.setAttribute("aria-label", `删除对话 ${session.title}`);
      item.append(open, del);
      sessionListEl.appendChild(item);
    });
  }

  function deleteSession(id) {
    sessions = sessions.filter((s) => s.id !== id);
    // 顺手清掉服务端的短期记忆，失败不影响界面（下次整理时也不会有孤儿历史）
    fetch(`/api/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
    if (currentSessionId === id) {
      currentSessionId = null;
      const next = sessions.slice().sort((a, b) => b.updatedAt - a.updatedAt)[0];
      saveSessions();
      switchSession(next ? next.id : null);
      return;
    }
    saveSessions();
    renderSessionList();
  }

  // 老会话只存在于浏览器：一次性导入服务端，之后由服务端短期记忆自己维护
  async function syncSessionIfNeeded(session) {
    if (!session || session.migrated) return;
    const texts = session.messages.filter((msg) => msg.kind === "text");
    session.migrated = true;
    saveSessions();
    if (!texts.length) return;
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(session.id)}/sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: texts.map((msg) => ({ role: msg.role, text: msg.text })) }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
    } catch (err) {
      session.migrated = false; // 失败就退标记，下次切进来再试
      saveSessions();
    }
  }

  function switchSession(id) {
    if (id && !sessions.some((s) => s.id === id)) id = null;
    currentSessionId = id;
    sessionToken += 1;
    chatRequestId += 1;
    busy = false;
    sendEl.disabled = false;
    saveSessions();

    const session = currentSession();
    if (session) syncSessionIfNeeded(session);
    messagesEl.replaceChildren();
    if (session && session.messages.length) {
      showConversation();
      session.messages.forEach((msg) => renderSessionMessage(msg));
      scrollMessages();
    } else {
      conversationEl.hidden = true;
      welcomeEl.hidden = false;
      newChatEl.hidden = false; // 主界面按钮常显，任何会话里都能一键回去
    }
    populateChatDataset();
    renderSessionList();
    refreshDatasets(); // 数据集列表回来后会把会话保存的「对话数据」恢复选中
  }

  // 把一条会话记录还原成界面消息（process 面板按数据集当前状态恢复）
  function renderSessionMessage(msg) {
    if (msg.kind === "text") {
      addMessage(msg.role === "user" ? "user" : "assistant", msg.text || "");
      return;
    }
    if (msg.kind === "upload") {
      addUserAttachment(msg.files || []);
      return;
    }
    if (msg.kind === "process" && msg.dsId) {
      const panel = newPanel();
      renderDatasetPanel(panel, {
        id: msg.dsId, name: msg.name, rows: msg.rows, columns: msg.columns || [], files: msg.files || [],
      });
      restoreProcessPanel(panel, msg.dsId);
    }
  }

  async function restoreProcessPanel(panel, dsId) {
    const apply = (ds) => {
      if (!panel.isConnected) return;
      renderSteps(panel, ds.layers || {});
      if (ds.status === "done") {
        finishPanel(panel, dsId);
      } else if (ds.status === "failed") {
        setPanelState(panel, "failed", "处理失败");
        panelMessage(panel, ds.error || "处理失败", "error");
      } else {
        setPanelState(panel, "running", "处理中");
        panelMessage(panel, "数仓处理中…");
      }
    };
    const tick = async () => {
      if (!panel.isConnected) return; // 会话已切走，恢复时再重新轮询
      try {
        const res = await fetch(`/api/datasets/${encodeURIComponent(dsId)}`);
        const payload = await res.json().catch(() => ({}));
        if (!res.ok || !payload.dataset) throw new Error(payload.detail || "数据集不存在");
        const ds = payload.dataset;
        apply(ds);
        if (ds.status === "running" || ds.status === "ready") {
          window.setTimeout(tick, 3000);
        } else {
          refreshDatasets();
        }
      } catch (err) {
        if (!panel.isConnected) return;
        setPanelState(panel, "failed", "已结束");
        panelMessage(panel, errorText(err), "error");
      }
    };
    tick();
  }

  sessionListEl.addEventListener("click", (event) => {
    const del = event.target.closest("[data-del]");
    if (del) {
      deleteSession(del.dataset.del);
      return;
    }
    const item = event.target.closest(".session-item");
    if (item && item.dataset.id !== currentSessionId) switchSession(item.dataset.id);
  });

  // 侧边栏可收起，折叠状态记住
  const SIDEBAR_KEY = "authdata.sidebarCollapsed";
  function setSidebarCollapsed(collapsed) {
    document.body.classList.toggle("sidebar-collapsed", collapsed);
    sidebarToggleEl.setAttribute("aria-expanded", String(!collapsed));
    try { window.localStorage.setItem(SIDEBAR_KEY, collapsed ? "1" : "0"); } catch (err) { /* 忽略 */ }
  }
  sidebarToggleEl.addEventListener("click", () => {
    setSidebarCollapsed(!document.body.classList.contains("sidebar-collapsed"));
  });

  // —— 会话状态与切换 ——
  let busy = false;
  let chatRequestId = 0;
  let sessionToken = 0;
  // 正在跑的那一条流：终止时既通知服务端，也断开本地连接
  let currentAbort = null;
  let currentRequestId = "";

  // 发送按钮在「发送」和「终止」之间切换，图标跟着换
  const SEND_ICON = sendEl.innerHTML;
  const STOP_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2.5" /></svg>';

  function setSending(on) {
    sendEl.classList.toggle("is-stop", on);
    sendEl.title = on ? "终止回答" : "发送消息";
    sendEl.setAttribute("aria-label", on ? "终止回答" : "发送消息");
    sendEl.innerHTML = on ? STOP_ICON : SEND_ICON;
    sendEl.disabled = false;   // 跑着的时候必须能点，否则没法终止
  }

  async function stopChat() {
    if (!busy) return;
    const rid = currentRequestId;
    // 先通知服务端：它会在下一个事件处收手，并跳过这一轮的落库与后台抽取
    if (rid) {
      fetch("/api/chat/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_id: rid }),
      }).catch(() => {});
    }
    // 再断开本地流：界面立刻停，不用等下一个 token
    if (currentAbort) currentAbort.abort();
  }

  function scrollMessages() {
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function showConversation() {
    if (!welcomeEl.hidden) welcomeEl.hidden = true;
    if (conversationEl.hidden) conversationEl.hidden = false;
    newChatEl.hidden = false;
  }

  function resetToWelcome() {
    sessionToken += 1;
    chatRequestId += 1;
    busy = false;
    sendEl.disabled = false;
    messagesEl.replaceChildren();
    conversationEl.hidden = true;
    welcomeEl.hidden = false;
    newChatEl.hidden = false; // 主界面按钮常显，任何会话里都能一键回去
    inputEl.value = "";
    autoResizeInput();
    inputEl.focus({ preventScroll: true });
    refreshDatasets();
  }

  // 回主界面：会话本体保留在侧边栏；在主界面直接发消息/上传会开启一个新会话
  function goHome() {
    switchSession(null);
    inputEl.focus({ preventScroll: true });
  }

  newChatEl.addEventListener("click", goHome);
  sidebarNewEl.addEventListener("click", goHome);

  function createAvatar(role) {
    const avatar = make("div", "avatar");
    if (role === "assistant") {
      const img = document.createElement("img");
      img.src = "/assets/icon.png";
      img.alt = "";
      img.draggable = false;
      avatar.appendChild(img);
    } else {
      avatar.textContent = "我";
    }
    return avatar;
  }

  // 轻量 Markdown 渲染：模型默认输出 Markdown，这里只覆盖常用的几种语法，
  // 先整体转义再按块处理，避免把模型输出当 HTML 执行。
  function renderMarkdown(raw) {
    const safe = (text) => String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    const inline = (text) => safe(text)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[\s（(])\*([^*\n]+)\*/g, "$1<em>$2</em>");

    const lines = String(raw || "").replace(/\r\n?/g, "\n").split("\n");
    const out = [];
    const isFence = (line) => /^\s*```/.test(line);
    const isTable = (line) => /^\s*\|.*\|\s*$/.test(line);
    const isHeading = (line) => /^#{1,4}\s+/.test(line);
    const isItem = (line) => /^\s*([-*+]|\d+[.)])\s+/.test(line);
    const splitCells = (line) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
    let index = 0;

    while (index < lines.length) {
      const line = lines[index];

      if (isFence(line)) {
        const buffer = [];
        index += 1;
        while (index < lines.length && !isFence(lines[index])) {
          buffer.push(lines[index]);
          index += 1;
        }
        index += 1;
        out.push(`<pre><code>${safe(buffer.join("\n"))}</code></pre>`);
        continue;
      }

      if (isTable(line)) {
        const rows = [];
        while (index < lines.length && isTable(lines[index])) {
          rows.push(splitCells(lines[index]));
          index += 1;
        }
        const isDivider = (cells) => cells.every((cell) => /^:?-{2,}:?$/.test(cell));
        const hasHead = rows.length >= 2 && isDivider(rows[1]);
        const head = hasHead ? rows[0] : null;
        const body = hasHead ? rows.slice(2) : rows;
        const parts = ["<table>"];
        if (head) {
          parts.push(`<thead><tr>${head.map((cell) => `<th>${inline(cell)}</th>`).join("")}</tr></thead>`);
        }
        if (body.length) {
          parts.push(`<tbody>${body
            .map((cells) => `<tr>${cells.map((cell) => `<td>${inline(cell)}</td>`).join("")}</tr>`)
            .join("")}</tbody>`);
        }
        parts.push("</table>");
        out.push(parts.join(""));
        continue;
      }

      if (isHeading(line)) {
        const level = Math.min(line.match(/^#{1,4}/)[0].length + 2, 6);
        out.push(`<h${level}>${inline(line.replace(/^#{1,4}\s+/, ""))}</h${level}>`);
        index += 1;
        continue;
      }

      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
        out.push("<hr>");
        index += 1;
        continue;
      }

      if (/^\s*\d+[.)]\s+/.test(line)) {
        const items = [];
        while (index < lines.length && /^\s*\d+[.)]\s+/.test(lines[index])) {
          items.push(lines[index].replace(/^\s*\d+[.)]\s+/, ""));
          index += 1;
        }
        out.push(`<ol>${items.map((item) => `<li>${inline(item)}</li>`).join("")}</ol>`);
        continue;
      }

      if (/^\s*[-*+]\s+/.test(line)) {
        const items = [];
        while (index < lines.length && /^\s*[-*+]\s+/.test(lines[index])) {
          items.push(lines[index].replace(/^\s*[-*+]\s+/, ""));
          index += 1;
        }
        out.push(`<ul>${items.map((item) => `<li>${inline(item)}</li>`).join("")}</ul>`);
        continue;
      }

      if (!line.trim()) {
        index += 1;
        continue;
      }

      const paragraph = [];
      while (index < lines.length && lines[index].trim()
             && !isFence(lines[index]) && !isTable(lines[index])
             && !isHeading(lines[index]) && !isItem(lines[index])) {
        paragraph.push(lines[index]);
        index += 1;
      }
      out.push(`<p>${paragraph.map(inline).join("<br>")}</p>`);
    }

    return out.join("");
  }

  // 「记住这条」：手动钉住入口 —— 由用户决定这段回答值得长期记住
  function makePinAction(text) {
    const wrap = make("div", "bubble-actions");
    const btn = make("button", "bubble-action", "记住这条");
    btn.type = "button";
    btn.title = "把这段回答压成一两条长期记忆（记口径，不记数字）";
    btn.addEventListener("click", async () => {
      const session = currentSession();
      btn.disabled = true;
      btn.textContent = "记住中…";
      try {
        const res = await fetch("/api/memory/pin", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text,
            dataset_id: (session && session.datasetId) || "",
            session_id: (session && session.id) || "",
          }),
        });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(payload.detail || `保存失败（HTTP ${res.status}）`);
        const saved = payload.saved || [];
        if (saved.length) {
          btn.textContent = `已记住 ${saved.length} 条`;
          btn.classList.add("done");
          showToast(saved.map((item) => item.text).join("；"));
        } else {
          btn.textContent = "没有可记的口径";
          btn.disabled = false;
          window.setTimeout(() => { if (btn.isConnected && !btn.classList.contains("done")) btn.textContent = "记住这条"; }, 2600);
        }
      } catch (err) {
        btn.textContent = "记住这条";
        btn.disabled = false;
        showToast(errorText(err));
      }
    });
    wrap.appendChild(btn);
    return wrap;
  }

  function addMessage(role, text) {
    showConversation();
    const row = make("div", `msg ${role}`);
    const bubble = make("div", "bubble");
    if (role === "assistant") {
      // 只有模型回复走 Markdown；用户输入一律按纯文本显示
      bubble.classList.add("markdown");
      bubble.innerHTML = renderMarkdown(text);
      bubble.appendChild(makePinAction(text));
    } else {
      bubble.textContent = text;
    }
    row.append(createAvatar(role), bubble);
    messagesEl.appendChild(row);
    scrollMessages();
    return bubble;
  }

  function addTyping() {
    showConversation();
    const row = make("div", "msg assistant");
    const bubble = make("div", "bubble typing-bubble");
    bubble.innerHTML = '<span class="dots" aria-label="正在思考"><i></i><i></i><i></i></span>';
    row.append(createAvatar("assistant"), bubble);
    messagesEl.appendChild(row);
    scrollMessages();
    return row;
  }

  // 流式回答的气泡：先显示状态行，收到第一个字之后状态行让位给正文
  function addStreamingBubble() {
    showConversation();
    const row = make("div", "msg assistant");
    const bubble = make("div", "bubble markdown");
    const status = make("div", "stream-status", "正在思考…");
    bubble.appendChild(status);
    row.append(createAvatar("assistant"), bubble);
    messagesEl.appendChild(row);
    scrollMessages();
    return { row, bubble, status };
  }

  async function send() {
    const text = inputEl.value.trim();
    if (!text || busy) return;

    const session = ensureSession();
    const requestId = ++chatRequestId;
    const token = sessionToken;
    // 这一轮的对外 id：终止接口靠它找回正在跑的那一条流
    const rid = (window.crypto && window.crypto.randomUUID)
      ? window.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
    currentRequestId = rid;
    currentAbort = new AbortController();
    // 多轮上下文由服务端短期记忆维护，这里只传会话 id
    busy = true;
    setSending(true);
    inputEl.value = "";
    autoResizeInput();
    pushMessage(session, { kind: "text", role: "user", text, datasetId: session.datasetId || "" });
    addMessage("user", text);
    const typing = addTyping();

    // 流式渲染：buffer 存全文，按帧重绘 Markdown；状态行显示"正在读取字段清单…"
    let buffer = "";
    let finalText = "";
    let bubble = null;
    let status = null;
    let lastPaint = 0;
    let failed = "";
    let stopped = false;   // 用户点了终止

    const alive = () => requestId === chatRequestId && token === sessionToken;

    const ensureBubble = () => {
      if (bubble) return;
      typing.remove();
      const built = addStreamingBubble();
      bubble = built.bubble;
      status = built.status;
    };

    const paint = (force) => {
      if (!bubble || !alive()) return;
      const now = performance.now();
      if (!force && now - lastPaint < 60) return;
      lastPaint = now;
      bubble.innerHTML = renderMarkdown(buffer);
      bubble.appendChild(make("span", "stream-caret", "▍"));
      scrollMessages();
    };

    const handleEvent = (event) => {
      const type = event.type;
      if (type === "delta") {
        ensureBubble();
        if (status) status.hidden = true;
        buffer += event.text || "";
        paint(false);
      } else if (type === "tool") {
        ensureBubble();
        if (status) {
          status.hidden = false;
          status.textContent = event.text || "正在处理…";
        }
        scrollMessages();
      } else if (type === "error") {
        failed = event.detail || "模型调用失败";
      } else if (type === "cancelled") {
        stopped = true;
      } else if (type === "done") {
        finalText = event.reply || "";
      }
    };

    try {
      const res = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          dataset_id: session.datasetId || "",
          session_id: session.id,
          request_id: rid,
        }),
        signal: currentAbort.signal,
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || `请求失败（HTTP ${res.status}）`);
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let pending = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        pending += decoder.decode(value, { stream: true });
        let index = pending.indexOf("\n");
        while (index >= 0) {
          const line = pending.slice(0, index).trim();
          pending = pending.slice(index + 1);
          index = pending.indexOf("\n");
          if (!line) continue;
          try {
            handleEvent(JSON.parse(line));
          } catch (err) {
            // 半行/坏行不该让整轮回答中断，跳过即可
          }
        }
      }
      if (failed) throw new Error(failed);
      if (stopped) {
        // 已终止：已经流出来的字留在气泡里标一下，不再当成完整回答记入会话
        typing.remove();
        if (alive() && bubble) {
          const tail = make("p", "stream-stopped", "（已终止）");
          bubble.appendChild(tail);
          bubble.classList.remove("markdown");
        }
        return;
      }

      const reply = (finalText || buffer).trim() || "（无响应）";
      // 回复始终记入原会话；若用户已切到别的会话，那边切回去就能看到
      pushMessage(session, { kind: "text", role: "assistant", text: reply });
      if (!alive()) return;
      typing.remove();
      if (!bubble) {
        addMessage("assistant", reply);
        return;
      }
      bubble.innerHTML = renderMarkdown(reply);
      bubble.appendChild(makePinAction(reply));
    } catch (err) {
      if (!alive()) return;
      typing.remove();
      // 主动终止：浏览器抛 AbortError，这不是失败，不要吓用户
      if (stopped || err.name === "AbortError") {
        if (bubble) {
          bubble.classList.remove("markdown");
          bubble.appendChild(make("p", "stream-stopped", "（已终止）"));
        } else {
          addMessage("assistant", "（已终止）");
        }
        return;
      }
      const message = `请求失败：${errorText(err)}`;
      if (bubble) {
        bubble.innerHTML = renderMarkdown(message);
      } else {
        addMessage("assistant", message);
      }
    } finally {
      if (requestId === chatRequestId) {
        busy = false;
        setSending(false);
        currentAbort = null;
        currentRequestId = "";
        inputEl.focus({ preventScroll: true });
      }
    }
  }

  function autoResizeInput() {
    inputEl.style.height = "auto";
    inputEl.style.height = `${Math.min(inputEl.scrollHeight, 150)}px`;
    inputShellEl.classList.toggle("has-value", inputEl.value.length > 0);
  }

  sendEl.addEventListener("click", () => {
    if (busy) stopChat();
    else send();
  });
  inputEl.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      if (!busy) send();
    }
  });
  inputEl.addEventListener("input", autoResizeInput);

  // —— 分析领域：只影响出图策略，并随上传一起透传 ——
  const DOMAINS = [
    ["auto", "通用"],
    ["finance", "财务金融"],
    ["academic", "学术科研"],
    ["macro", "宏观经济"],
    ["retail", "电商零售"],
    ["industry", "工业制造"],
    ["medical", "医疗健康"],
    ["hr", "人力资源"],
  ];
  const DOMAIN_LABELS = Object.fromEntries(DOMAINS);
  const DOMAIN_KEY = "authdata.domain";

  function readStoredDomain() {
    try {
      const saved = window.localStorage.getItem(DOMAIN_KEY) || "auto";
      return DOMAIN_LABELS[saved] ? saved : "auto";
    } catch (err) {
      return "auto";
    }
  }

  let currentDomain = readStoredDomain();

  function renderDomains() {
    const fragment = document.createDocumentFragment();
    DOMAINS.forEach(([key, label]) => {
      const chip = make("button", `domain-chip${key === currentDomain ? " active" : ""}`, label);
      chip.type = "button";
      chip.dataset.domain = key;
      chip.title = key === "auto" ? "不指定领域，按通用规则出图" : `${label}（再点一次取消）`;
      chip.setAttribute("aria-pressed", String(key === currentDomain));
      fragment.appendChild(chip);
    });
    domainsEl.replaceChildren(fragment);
  }

  domainsEl.addEventListener("click", (event) => {
    const chip = event.target.closest(".domain-chip");
    if (!chip) return;
    const key = chip.dataset.domain;
    currentDomain = key === currentDomain && key !== "auto" ? "auto" : key;
    try {
      window.localStorage.setItem(DOMAIN_KEY, currentDomain);
    } catch (err) {
      // 本地存储不可用时只影响偏好记忆，不影响当前选择
    }
    renderDomains();
  });

  const domainTipText = "支持 CSV / Excel；多份同结构文件会按列名并集合并；领域影响出图模板与回答角色口吻，不选则用通用角色。";
  domainTipEl.title = domainTipText;
  domainTipEl.setAttribute("aria-label", `说明：${domainTipText}`);

  // —— 数据工作流：上传 → 合并 → HDFS → 四层 → 出图 ——
  const LAYERS = [
    ["hdfs", "上传 HDFS"],
    ["ods", "ODS 原始层"],
    ["dwd", "DWD 明细层"],
    ["dws", "DWS 汇总层"],
    ["ads", "ADS 应用层"],
  ];
  const STEP_STATES = ["pending", "running", "done", "failed"];
  const STEP_STATE_LABELS = { pending: "等待中", running: "处理中", done: "已完成", failed: "失败" };
  const CHECK_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 6.5"/></svg>';
  const CROSS_SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m7 7 10 10M17 7 7 17"/></svg>';

  let uploadInFlight = false;

  function syncUploadControls() {
    uploadBtn.disabled = uploadInFlight;
    heroUploadBtn.disabled = uploadInFlight;
    uploadBtn.setAttribute("aria-busy", String(uploadInFlight));
    heroUploadBtn.setAttribute("aria-busy", String(uploadInFlight));
  }

  function newPanel() {
    showConversation();
    const row = make("div", "msg assistant");
    const panel = make("div", "panel");
    row.append(createAvatar("assistant"), panel);
    messagesEl.appendChild(row);
    scrollMessages();
    return panel;
  }

  function panelMessage(panel, text, variant = "") {
    let el = panel.querySelector(".panel-msg");
    if (!el) {
      el = make("div", "panel-msg");
      const actions = panel.querySelector(".panel-actions");
      if (actions) panel.insertBefore(el, actions);
      else panel.appendChild(el);
    }
    el.textContent = text;
    el.classList.toggle("error", variant === "error");
    el.classList.toggle("success", variant === "success");
    scrollMessages();
  }

  function setPanelState(panel, tone, label) {
    const stateEl = panel.querySelector(".panel-state");
    if (!stateEl) return;
    stateEl.className = `panel-state ${tone}`;
    stateEl.textContent = label;
  }

  function renderSteps(panel, layerStatus) {
    let steps = panel.querySelector(".steps");
    if (!steps) {
      steps = make("div", "steps");
      steps.setAttribute("role", "list");
      steps.setAttribute("aria-label", "数仓处理进度");
      panel.appendChild(steps);
    }
    const status = layerStatus && typeof layerStatus === "object" ? layerStatus : {};
    steps.innerHTML = LAYERS.map(([key, label], index) => {
      const rawState = status[key];
      const state = STEP_STATES.includes(rawState) ? rawState : "pending";
      let mark = String(index + 1).padStart(2, "0");
      if (state === "done") mark = CHECK_SVG;
      else if (state === "failed") mark = CROSS_SVG;
      else if (state === "running") mark = '<span class="step-spinner" aria-hidden="true"></span>';
      return `<div class="step ${state}" role="listitem" aria-label="${label}：${STEP_STATE_LABELS[state]}">
        <span class="step-dot" aria-hidden="true">${mark}</span>
        <span class="step-label">${label}</span>
      </div>`;
    }).join("");
  }

  function buildPanelTop({ iconName = "file", tone = "running", stateLabel, title, badgeText = "" }) {
    const top = make("div", "panel-top");
    const icon = make("span", "panel-icon");
    icon.innerHTML = ICONS[iconName] || ICONS.file;

    const group = make("div", "panel-title-group");
    const kicker = make("div", "panel-kicker");
    kicker.append(document.createTextNode("DATASET PIPELINE"), make("span", `panel-state ${tone}`, stateLabel));

    const head = make("div", "panel-head");
    head.append(document.createTextNode(title));
    if (badgeText) head.appendChild(make("span", "badge", badgeText));
    group.append(kicker, head);
    top.append(icon, group);
    return top;
  }

  function renderUploadingPanel(panel, files) {
    panel.replaceChildren();
    panel.appendChild(buildPanelTop({
      iconName: "fileUp",
      tone: "running",
      stateLabel: "上传中",
      title: `正在上传 ${files.length} 个文件…`,
    }));

    const meta = make("div", "panel-meta");
    const list = make("div", "panel-file-list");
    files.forEach((file) => {
      const row = make("span", "panel-file");
      row.innerHTML = ICONS.file;
      row.append(make("strong", "", file.name || "未命名文件"), make("span", "", formatSize(file.size)));
      list.appendChild(row);
    });
    meta.appendChild(list);
    panel.appendChild(meta);

    renderSteps(panel, {});
    panelMessage(panel, "正在读取文件并合并字段…");
  }

  function renderDatasetPanel(panel, ds) {
    const columns = Array.isArray(ds.columns) ? ds.columns : [];
    const rowCount = formatNumber(ds.rows);
    panel.replaceChildren();
    panel.appendChild(buildPanelTop({
      iconName: "file",
      tone: "running",
      stateLabel: "处理中",
      title: ds.name || ds.id || "数据集",
      badgeText: `${rowCount} 行 · ${columns.length} 列`,
    }));

    const meta = make("div", "panel-meta");
    const list = make("div", "panel-file-list");
    (Array.isArray(ds.files) ? ds.files : []).forEach((file) => {
      const row = make("span", "panel-file");
      row.innerHTML = ICONS.file;
      row.append(
        make("strong", "", file.name || "文件"),
        make("span", "", `${formatNumber(file.rows)} 行 · ${formatNumber(file.columns)} 列`),
      );
      list.appendChild(row);
    });
    meta.appendChild(list);

    if (columns.length) {
      const columnsRow = make("div", "panel-columns");
      columnsRow.appendChild(make("span", "panel-columns-label", "合并字段"));
      const tags = make("div", "column-tags");
      columns.forEach((column) => tags.appendChild(make("span", "column-tag", String(column))));
      columnsRow.appendChild(tags);
      meta.appendChild(columnsRow);
    }
    panel.appendChild(meta);

    renderSteps(panel, {});
    panelMessage(panel, "文件已合并，正在启动数仓处理…");
  }

  function addUserAttachment(files) {
    showConversation();
    const row = make("div", "msg user");
    const bubble = make("div", "bubble attachment-bubble");
    const icon = make("span", "attachment-icon");
    icon.innerHTML = ICONS.fileUp;
    const copy = make("div", "attachment-copy");
    copy.append(
      make("strong", "", `上传了 ${files.length} 个数据文件`),
      make("span", "", files.map((file) => file.name).join(" · ")),
    );
    bubble.append(icon, copy);
    row.append(createAvatar("user"), bubble);
    messagesEl.appendChild(row);
    scrollMessages();
  }

  function finishPanel(panel, dsId) {
    setPanelState(panel, "done", "已完成");
    panelMessage(panel, "四层处理完成，可以查看数据洞察了。", "success");
    const oldActions = panel.querySelector(".panel-actions");
    if (oldActions) oldActions.remove();

    const actions = make("div", "panel-actions");
    const previewBtn = make("button", "action-btn");
    previewBtn.type = "button";
    previewBtn.innerHTML = `${ICONS.database}<span>查看数据</span>${ICONS.arrow}`;
    previewBtn.addEventListener("click", () => openDrawer(dsId, "preview"));
    const btn = make("button", "action-btn");
    btn.type = "button";
    btn.innerHTML = `${ICONS.chart}<span>打开数据图表</span>${ICONS.arrow}`;
    btn.addEventListener("click", () => openDrawer(dsId, "charts"));
    actions.append(previewBtn, btn);
    panel.appendChild(actions);
    scrollMessages();
  }

  function pollJob(panel, jobId, dsId) {
    const tick = async () => {
      try {
        const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(payload.detail || "任务状态查询失败");
        const job = payload.job || {};
        const attached = panel.isConnected;

        if (job.status === "done") {
          if (attached) {
            renderSteps(panel, job.layer_status);
            finishPanel(panel, dsId);
          }
          refreshDatasets();
          return;
        }
        if (job.status === "failed") {
          if (attached) {
            renderSteps(panel, job.layer_status);
            setPanelState(panel, "failed", "处理失败");
            panelMessage(panel, job.error || job.message || "处理失败", "error");
          }
          refreshDatasets();
          return;
        }

        if (attached) {
          renderSteps(panel, job.layer_status);
          setPanelState(panel, "running", "处理中");
          panelMessage(panel, job.message || job.stage_name || "处理中…");
        }
      } catch (err) {
        if (panel.isConnected) {
          setPanelState(panel, "failed", "连接中断");
          panelMessage(panel, `任务状态查询失败：${errorText(err)}`, "error");
        }
        return;
      }
      window.setTimeout(tick, 2000);
    };
    window.setTimeout(tick, 700);
  }

  async function handleFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    if (uploadInFlight) {
      showToast("文件正在上传，请稍候再试。");
      return;
    }

    const session = ensureSession();
    uploadInFlight = true;
    syncUploadControls();
    pushMessage(session, {
      kind: "upload",
      files: files.map((file) => ({ name: file.name, size: file.size })),
    });
    addUserAttachment(files);
    const panel = newPanel();
    renderUploadingPanel(panel, files);

    try {
      const form = new FormData();
      files.forEach((file) => form.append("files", file, file.name));
      form.append("domain", currentDomain);

      const res = await fetch("/api/datasets/upload", { method: "POST", body: form });
      const payload = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(payload.detail || `上传失败（HTTP ${res.status}）`);
      const ds = payload.dataset;
      if (!ds || !ds.id) throw new Error("服务端没有返回数据集信息");

      // 处理面板入会话：之后任何时候切回这条对话，都能按数据集状态恢复现场
      pushMessage(session, {
        kind: "process",
        dsId: ds.id,
        name: ds.name,
        rows: ds.rows,
        columns: ds.columns || [],
        files: ds.files || [],
      });
      renderDatasetPanel(panel, ds);

      const runRes = await fetch(`/api/datasets/${encodeURIComponent(ds.id)}/run`, { method: "POST" });
      const runPayload = await runRes.json().catch(() => ({}));
      if (!runRes.ok) throw new Error(runPayload.detail || `任务启动失败（HTTP ${runRes.status}）`);
      const jobId = runPayload.job && runPayload.job.job_id;
      if (!jobId) throw new Error("任务启动失败：缺少任务编号");

      pollJob(panel, jobId, ds.id);
    } catch (err) {
      setPanelState(panel, "failed", "处理失败");
      panelMessage(panel, `失败：${errorText(err)}`, "error");
      pushMessage(session, { kind: "text", role: "assistant", text: `上传处理失败：${errorText(err)}` });
    } finally {
      uploadInFlight = false;
      syncUploadControls();
      fileInput.value = "";
    }
  }

  uploadBtn.addEventListener("click", () => {
    if (!uploadInFlight) fileInput.click();
  });
  heroUploadBtn.addEventListener("click", () => {
    if (!uploadInFlight) fileInput.click();
  });
  fileInput.addEventListener("change", () => handleFiles(fileInput.files));

  // —— 拖拽上传 ——
  let dragDepth = 0;
  const isFileDrag = (event) => Array.from((event.dataTransfer && event.dataTransfer.types) || []).includes("Files");
  const hideDropOverlay = () => {
    dragDepth = 0;
    dropOverlayEl.classList.remove("visible");
  };

  window.addEventListener("dragenter", (event) => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    dragDepth += 1;
    dropOverlayEl.classList.add("visible");
  });
  window.addEventListener("dragover", (event) => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
  });
  window.addEventListener("dragleave", (event) => {
    if (!isFileDrag(event)) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) dropOverlayEl.classList.remove("visible");
  });
  window.addEventListener("drop", (event) => {
    if (!isFileDrag(event)) return;
    event.preventDefault();
    hideDropOverlay();
    handleFiles(event.dataTransfer.files);
  });
  window.addEventListener("blur", hideDropOverlay);

  // —— 最近完成的数据集与下拉数据源 ——
  let completedDatasets = [];
  let datasetRefreshSeq = 0;

  function updateChartTabState() {
    const count = completedDatasets.length;
    readyCountEl.textContent = String(count);
    readyCountEl.hidden = count === 0;
    chartsTabEl.hidden = count === 0;
    chartsTabCountEl.textContent = count > 99 ? "99+" : String(count);
    chartsTabCountEl.hidden = count === 0;
  }

  function renderRecentDatasets() {
    recentEl.hidden = completedDatasets.length === 0;
    recentListEl.replaceChildren();
    if (!completedDatasets.length) return;

    const fragment = document.createDocumentFragment();
    completedDatasets.slice(0, 3).forEach((dataset) => {
      const name = dataset.name || dataset.id;
      const domain = dataset.domain && dataset.domain !== "auto" ? DOMAIN_LABELS[dataset.domain] || "通用" : "通用";
      const columnCount = Array.isArray(dataset.columns) ? dataset.columns.length : 0;

      const card = make("button", "recent-card");
      card.type = "button";
      card.dataset.id = dataset.id;
      card.title = `打开「${name}」的数据会话`;

      const icon = make("span", "recent-icon");
      icon.innerHTML = ICONS.database;

      const main = make("span", "recent-main");
      const meta = make("span", "recent-meta");
      meta.append(
        make("span", "", `${formatNumber(dataset.rows)} 行 · ${columnCount} 个字段`),
        make("span", "meta-dot"),
        make("span", "meta-domain", domain),
      );
      main.append(make("span", "recent-name", name), meta);

      const arrow = make("span", "recent-arrow");
      arrow.innerHTML = ICONS.arrow;
      card.append(icon, main, arrow);
      fragment.appendChild(card);
    });
    recentListEl.appendChild(fragment);
  }

  function populateDatasetSelect() {
    const previous = activeDatasetId || drawerDatasetsEl.value;
    drawerDatasetsEl.replaceChildren();
    completedDatasets.forEach((dataset) => {
      const option = document.createElement("option");
      option.value = dataset.id;
      option.textContent = dataset.name || dataset.id;
      drawerDatasetsEl.appendChild(option);
    });
    drawerDatasetsEl.disabled = completedDatasets.length === 0;
    const exists = completedDatasets.some((dataset) => dataset.id === previous);
    if (exists) drawerDatasetsEl.value = previous;
    else if (completedDatasets.length) drawerDatasetsEl.value = completedDatasets[0].id;
  }

  // 会话内选择「对话数据」：选项就是全局最近完成的数据集，选择随会话保存
  function populateChatDataset() {
    if (!chatDatasetEl) return;
    const session = currentSession();
    const wanted = session ? session.datasetId || "" : "";
    chatDatasetEl.replaceChildren();
    const empty = document.createElement("option");
    empty.value = "";
    empty.textContent = "不选择数据";
    chatDatasetEl.appendChild(empty);
    completedDatasets.forEach((dataset) => {
      const option = document.createElement("option");
      option.value = dataset.id;
      option.textContent = dataset.name || dataset.id;
      chatDatasetEl.appendChild(option);
    });
    if (!completedDatasets.length) {
      // 数据集列表还没加载回来（如刚刷新页面），只清空下拉显示，不动会话里保存的选择
      chatDatasetEl.value = "";
      return;
    }
    const exists = completedDatasets.some((dataset) => dataset.id === wanted);
    chatDatasetEl.value = exists ? wanted : "";
    if (session && session.datasetId !== chatDatasetEl.value) {
      session.datasetId = chatDatasetEl.value;
      saveSessions();
    }
  }

  chatDatasetEl.addEventListener("change", () => {
    const session = ensureSession();
    session.datasetId = chatDatasetEl.value;
    saveSessions();
  });

  async function refreshDatasets() {
    const seq = ++datasetRefreshSeq;
    try {
      const res = await fetch("/api/datasets");
      if (!res.ok) return false;
      const payload = await res.json();
      if (seq !== datasetRefreshSeq) return null;
      completedDatasets = (Array.isArray(payload.items) ? payload.items : []).filter((item) => item && item.status === "done");
      updateChartTabState();
      renderRecentDatasets();
      populateDatasetSelect();
      populateChatDataset();
      if (drawerOpen && completedDatasets.length === 0) renderDrawerEmpty();
      return true;
    } catch (err) {
      return false;
    }
  }

  recentListEl.addEventListener("click", (event) => {
    const card = event.target.closest(".recent-card");
    if (card) openDrawer(card.dataset.id, "preview");
  });
  recentAllEl.addEventListener("click", () => openDrawer(null, "preview"));
  openChartsBtn.addEventListener("click", () => openDrawer(null, "charts"));

  // —— 数据会话抽屉：预览 + 图表两个视图，出图只是其中一项功能 ——
  let drawerOpen = false;
  let activeDatasetId = null;
  let activeView = "preview"; // preview | charts | events | memory
  let chartsLoadedFor = null; // 图表已加载的数据集，切视图来回不用重算
  let chartInstances = [];
  let chartLoadToken = 0;
  let chartAbort = null;
  let previewCache = new Map(); // `${dsId}:${tableKey}:${offset}` -> 预览页数据
  let previewLayers = new Map(); // dsId -> 可预览的层/表清单
  let previewState = { dsId: null, tableKey: "csv", offset: 0, limit: 50, total: 0 };
  let previewToken = 0;
  let lastFocusedBeforeDrawer = null;
  let resizeFrame = 0;

  const CHART_PALETTE = ["#7da6ff", "#5fe0c5", "#ffc077", "#a594ff", "#5ad1e0", "#ff8290", "#93b8ff", "#c5e78d"];

  function disposeCharts() {
    chartInstances.splice(0).forEach((chart) => {
      try {
        chart.dispose();
      } catch (err) {
        // 容器已被重绘时忽略释放错误
      }
    });
  }

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && drawerOpen) closeDrawer();
  });

  drawerEl.addEventListener("keydown", (event) => {
    if (event.key !== "Tab" || !drawerOpen) return;
    const focusables = Array.from(
      drawerEl.querySelectorAll('button:not([disabled]), select:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'),
    ).filter((node) => node.offsetParent !== null);
    if (!focusables.length) {
      event.preventDefault();
      return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  function setDrawerOpen(open) {
    if (drawerOpen === open) return;
    drawerOpen = open;
    drawerEl.classList.toggle("open", open);
    drawerBackdropEl.classList.toggle("open", open);
    drawerEl.setAttribute("aria-hidden", String(!open));
    chartsTabEl.setAttribute("aria-expanded", String(open));

    if (open) {
      lastFocusedBeforeDrawer = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      window.setTimeout(() => {
        if (drawerOpen) drawerCloseEl.focus({ preventScroll: true });
      }, 80);
    } else {
      chartLoadToken += 1;
      previewToken += 1;
      chartsLoadedFor = null;
      if (chartAbort) chartAbort.abort();
      disposeCharts();
      if (lastFocusedBeforeDrawer && lastFocusedBeforeDrawer.isConnected) {
        lastFocusedBeforeDrawer.focus({ preventScroll: true });
      }
      lastFocusedBeforeDrawer = null;
    }
  }

  function closeDrawer() {
    setDrawerOpen(false);
  }

  function clearChartMeta() {
    chartMetaEl.replaceChildren();
    chartMetaEl.hidden = true;
  }

  function renderDrawerEmpty() {
    activeDatasetId = null;
    chartLoadToken += 1;
    previewToken += 1;
    chartsLoadedFor = null;
    disposeCharts();
    clearChartMeta();
    // 没有数据集时也保留视图切换：活动记录和记忆不依赖某一份数据
    viewTabsEl.hidden = false;
    chartsPaneEl.hidden = true;
    eventsPaneEl.hidden = true;
    memoryPaneEl.hidden = true;
    previewPaneEl.hidden = false;
    previewPaneEl.classList.remove("has-table");
    previewPaneEl.innerHTML = `
      <div class="drawer-empty">
        <div class="empty-visual" aria-hidden="true">${ICONS.emptyChart}</div>
        <h3>还没有可探索的数据集</h3>
        <p>上传 CSV 或 Excel，完成数仓处理后就能在这里直接翻看数据内容，再一键生成图表。</p>
        <button class="action-btn" id="drawerEmptyUpload" type="button">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V4M7.5 8.5 12 4l4.5 4.5M5 20h14"/></svg>
          <span>上传数据文件</span>
        </button>
      </div>`;
    const uploadHere = previewPaneEl.querySelector("#drawerEmptyUpload");
    if (uploadHere) {
      uploadHere.addEventListener("click", () => {
        if (uploadInFlight) {
          showToast("文件正在上传，请稍候再试。");
          return;
        }
        closeDrawer();
        fileInput.click();
      });
    }
    setView(activeView);
  }

  // 视图切换：面板常驻 DOM，图表实例和预览页都保留，来回切不用重新请求
  function setView(view) {
    const views = ["charts", "events", "memory"];
    activeView = views.includes(view) ? view : "preview";
    viewTabsEl.querySelectorAll(".view-tab").forEach((tab) => {
      const active = tab.dataset.view === activeView;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", String(active));
    });
    previewPaneEl.hidden = activeView !== "preview";
    chartsPaneEl.hidden = activeView !== "charts";
    eventsPaneEl.hidden = activeView !== "events";
    memoryPaneEl.hidden = activeView !== "memory";
    // 活动记录和记忆是「这次操作留下的痕迹」，没有数据集也该能看
    if (activeView === "events") {
      loadEvents();
      return;
    }
    if (activeView === "memory") {
      loadMemory();
      return;
    }
    if (!activeDatasetId) return;
    if (activeView === "charts") {
      if (chartsLoadedFor !== activeDatasetId) loadCharts(activeDatasetId);
      else if (chartInstances.length) {
        // 从预览切回来时容器尺寸可能变了，重排一次
        window.requestAnimationFrame(() => {
          chartInstances.forEach((chart) => {
            if (chart && !chart.isDisposed()) chart.resize();
          });
        });
      }
    } else {
      const offset = previewState.dsId === activeDatasetId ? previewState.offset : 0;
      loadPreview(activeDatasetId, offset);
    }
  }

  // —— 活动记录：后端事件表的时间线，最新的在前 ——
  // 事件表只记「对文件做了什么」，问答不在其中（看对话记录即可）
  const EVENT_LABELS = {
    upload: "上传数据",
    pipeline: "数仓处理",
    chart: "生成图表",
    preview: "查看数据",
    note: "写入记忆",
  };
  let eventsToken = 0;

  function eventSummary(item) {
    const payload = item.payload || {};
    switch (item.type) {
      case "upload":
        return `${payload.name || "数据集"} · ${payload.rows ?? "?"} 行 × ${payload.columns ?? "?"} 列`;
      case "pipeline":
        return `${payload.stage_name || item.stage || "处理"}${item.status === "failed" ? " 失败" : " 完成"}`
          + (payload.message ? ` · ${payload.message}` : "");
      case "chart":
        return `${payload.charts ?? 0} 张图表`;
      case "preview":
        return `${payload.table || item.stage} · 第 1 页 ${payload.rows ?? 0} 行`;
      case "note":
        return `${payload.count ?? 0} 条：${(payload.texts || []).join("；")}`;
      default:
        return item.stage || "";
    }
  }

  async function loadEvents() {
    const token = ++eventsToken;
    const dsId = activeDatasetId || "";
    eventsPaneEl.innerHTML = `
      <div class="drawer-loading">
        <div class="loading-caption"><span class="spinner"></span><span class="loading-text">正在读取活动记录…</span></div>
      </div>`;
    try {
      const query = new URLSearchParams({ limit: "120" });
      if (dsId) query.set("dataset_id", dsId);
      const res = await fetch(`/api/events?${query.toString()}`);
      const payload = await res.json().catch(() => ({}));
      if (token !== eventsToken || activeView !== "events") return;
      if (!res.ok) throw new Error(payload.detail || `读取失败（HTTP ${res.status}）`);
      renderEvents(payload.items || [], dsId);
    } catch (err) {
      if (token !== eventsToken) return;
      eventsPaneEl.innerHTML = `<div class="drawer-empty"><h3>活动记录读取失败</h3><p>${errorText(err)}</p></div>`;
    }
  }

  function renderEvents(items, dsId) {
    eventsPaneEl.replaceChildren();
    const head = make("div", "events-head");
    // 出问题时先看这里：接口只回一句「请求失败」，堆栈和真实原因在日志里
    const logBtn = make("button", "log-link", "错误日志");
    logBtn.type = "button";
    logBtn.addEventListener("click", () => loadLogs());
    head.append(
      make("span", "events-title", dsId ? "当前数据集的活动" : "全部活动"),
      make("span", "events-note", `${items.length} 条 · 最新的在前`),
      logBtn,
    );
    eventsPaneEl.appendChild(head);

    if (!items.length) {
      eventsPaneEl.appendChild(make("div", "events-empty", "还没有记录。上传数据、跑四层或提问之后，这里会留下痕迹。"));
      return;
    }

    const list = make("div", "events-list");
    items.forEach((item) => {
      const row = make("div", `event-row${item.status === "failed" ? " is-failed" : ""}`);
      const dot = make("span", "event-dot");
      const body = make("div", "event-body");
      const top = make("div", "event-top");
      top.append(
        make("span", "event-type", EVENT_LABELS[item.type] || item.type),
        make("span", "event-time", String(item.ts || "").slice(5)),
      );

      // 点开看原始细节：摘要只够扫一眼，排查问题要看到 payload 原文和事件 id
      const detail = make("div", "event-detail");
      detail.hidden = true;
      detail.dataset.loaded = "1";
      [
        ["事件 id", item.id],
        ["所属会话", item.session_id || "—"],
        ["数据集", item.dataset_id || "—"],
        ["阶段", item.stage || "—"],
        ["状态", item.status || "—"],
        ["时间", item.ts || ""],
      ].forEach(([key, value]) => {
        const line = make("div", "event-meta");
        line.append(make("span", "event-meta-key", key), make("span", "event-meta-val", String(value)));
        detail.appendChild(line);
      });
      const raw = make("pre", "event-raw", JSON.stringify(item.payload || {}, null, 2));
      detail.appendChild(raw);

      row.addEventListener("click", () => {
        const open = detail.hidden;
        detail.hidden = !open;
        row.classList.toggle("is-open", open);
      });

      body.append(top, make("p", "event-summary", eventSummary(item)), detail);
      row.append(dot, body);
      list.appendChild(row);
    });
    eventsPaneEl.appendChild(list);
  }

  // —— 错误日志：点「错误日志」进来，看到的是 data/logs/app.log 的最近若干条 ——
  async function loadLogs() {
    const token = ++eventsToken;
    eventsPaneEl.innerHTML = `
      <div class="drawer-loading">
        <div class="loading-caption"><span class="spinner"></span><span class="loading-text">正在读取错误日志…</span></div>
      </div>`;
    try {
      const res = await fetch("/api/logs?limit=120");
      const payload = await res.json().catch(() => ({}));
      if (token !== eventsToken || activeView !== "events") return;
      if (!res.ok) throw new Error(payload.detail || `读取失败（HTTP ${res.status}）`);
      renderLogs(payload.items || []);
    } catch (err) {
      if (token !== eventsToken) return;
      eventsPaneEl.innerHTML = `<div class="drawer-empty"><h3>错误日志读取失败</h3><p>${errorText(err)}</p></div>`;
    }
  }

  function renderLogs(items) {
    eventsPaneEl.replaceChildren();
    const head = make("div", "events-head");
    const back = make("button", "log-link", "← 返回活动记录");
    back.type = "button";
    back.addEventListener("click", () => loadEvents());
    const clear = make("button", "log-link", "清空");
    clear.type = "button";
    clear.addEventListener("click", async () => {
      if (!window.confirm("清空服务端日志？已保存的记录会一起删除。")) return;
      await fetch("/api/logs", { method: "DELETE" }).catch(() => {});
      loadLogs();
    });
    head.append(make("span", "events-title", "错误日志"), back, clear);
    eventsPaneEl.appendChild(head);

    if (!items.length) {
      eventsPaneEl.appendChild(make("div", "events-empty", "还没有记录。出错时这里会留下时间、来源和堆栈。"));
      return;
    }

    const list = make("div", "events-list");
    items.forEach((item) => {
      const row = make("div", `event-row${item.level === "error" ? " is-failed" : ""}`);
      const body = make("div", "event-body");
      const top = make("div", "event-top");
      const levelText = item.level === "error" ? "错误" : item.level === "warn" ? "警告" : "信息";
      top.append(
        make("span", "event-type", `${levelText} · ${item.tag || "app"}`),
        make("span", "event-time", String(item.ts || "").slice(5)),
      );

      const detail = make("div", "event-detail");
      detail.hidden = true;
      const extra = item.extra || {};
      Object.keys(extra).forEach((key) => {
        const line = make("div", "event-meta");
        line.append(make("span", "event-meta-key", key), make("span", "event-meta-val", String(extra[key])));
        detail.appendChild(line);
      });
      if (item.trace) {
        detail.appendChild(make("pre", "event-raw", item.trace));
      }

      row.addEventListener("click", () => {
        detail.hidden = !detail.hidden;
        row.classList.toggle("is-open", !detail.hidden);
      });

      body.append(top, make("p", "event-summary", item.message || ""), detail);
      row.append(body);
      list.appendChild(row);
    });
    eventsPaneEl.appendChild(list);
  }

  // —— 记忆：这一版只写不读，面板就是给人看「到底记了些什么」的 ——
  const MEMORY_KIND_LABELS = {
    preference: "偏好",
    fact: "事实",
    constraint: "口径约束",
    conclusion: "结论",
    correction: "纠正",
  };
  let memoryToken = 0;
  // 画像面板的展开状态放在外面：记忆列表每次操作后整体重渲染，状态不能被重建冲掉
  let profileOpen = false;

  async function loadMemory() {
    const token = ++memoryToken;
    memoryPaneEl.innerHTML = `
      <div class="drawer-loading">
        <div class="loading-caption"><span class="spinner"></span><span class="loading-text">正在读取记忆…</span></div>
      </div>`;
    try {
      const res = await fetch("/api/memory");
      const payload = await res.json().catch(() => ({}));
      if (token !== memoryToken || activeView !== "memory") return;
      if (!res.ok) throw new Error(payload.detail || `读取失败（HTTP ${res.status}）`);
      renderMemory(payload.items || []);
    } catch (err) {
      if (token !== memoryToken) return;
      memoryPaneEl.innerHTML = `<div class="drawer-empty"><h3>记忆读取失败</h3><p>${errorText(err)}</p></div>`;
    }
  }

  function renderMemory(items) {
    memoryPaneEl.replaceChildren();

    const head = make("div", "events-head");
    const profileBtn = make("button", "memory-toggle", "我的画像");
    profileBtn.type = "button";
    profileBtn.setAttribute("aria-expanded", String(profileOpen));
    head.append(
      make("span", "events-title", "长期记忆"),
      make("span", "events-note", `${items.length} 条 · 按需召回`),
      profileBtn,
    );
    memoryPaneEl.appendChild(head);

    // 画像：默认收起，点按钮才读接口。它是每轮都注入的「名片」，所以不放列表里混着看
    const profileBox = make("div", "profile-box");
    profileBox.hidden = !profileOpen;
    memoryPaneEl.appendChild(profileBox);
    profileBtn.addEventListener("click", () => {
      profileOpen = !profileOpen;
      profileBox.hidden = !profileOpen;
      profileBtn.setAttribute("aria-expanded", String(profileOpen));
      if (profileOpen) loadProfile(profileBox);
    });
    if (profileOpen) loadProfile(profileBox);

    const form = make("form", "memory-form");
    const scopeSelect = make("select", "memory-select");
    [{ value: "global", label: "全局（所有数据集）" }]
      .concat(activeDatasetId ? [{ value: activeDatasetId, label: "仅当前数据集" }] : [])
      .forEach((opt) => {
        const node = make("option", "", opt.label);
        node.value = opt.value;
        scopeSelect.appendChild(node);
      });
    const kindSelect = make("select", "memory-select");
    Object.entries(MEMORY_KIND_LABELS).forEach(([value, label]) => {
      const node = make("option", "", label);
      node.value = value;
      kindSelect.appendChild(node);
    });
    const textarea = make("textarea", "memory-input");
    textarea.rows = 2;
    textarea.placeholder = "记一条口径或结论，例如：管理费按部门口径统计，不含事业部（不要记具体数字，会过时）";
    const submit = make("button", "memory-submit", "记住");
    submit.type = "submit";
    const row = make("div", "memory-form-row");
    row.append(scopeSelect, kindSelect, submit);
    form.append(textarea, row);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = textarea.value.trim();
      if (!text) return;
      submit.disabled = true;
      try {
        const res = await fetch("/api/memory", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, scope: scopeSelect.value, kind: kindSelect.value }),
        });
        const payload = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(payload.detail || `保存失败（HTTP ${res.status}）`);
        if (!payload.ok) throw new Error(payload.detail || "没有写入");
        textarea.value = "";
        loadMemory();
      } catch (err) {
        showToast(errorText(err));
      } finally {
        submit.disabled = false;
      }
    });
    memoryPaneEl.appendChild(form);

    if (!items.length) {
      memoryPaneEl.appendChild(make("div", "events-empty", "还没有记忆。对话里明确说过的口径会被自动记下，也可以在下面手写一条。"));
      return;
    }

    const list = make("div", "memory-list");
    items.forEach((item) => {
      const card = make("div", "memory-card");
      const top = make("div", "memory-top");
      const kind = make("span", `memory-kind kind-${item.kind || "fact"}`,
        MEMORY_KIND_LABELS[item.kind] || "事实");
      const scope = make("span", "memory-scope",
        item.scope === "global" ? "全局" : (item.scope === activeDatasetId ? "当前数据集" : item.scope));
      const time = make("span", "memory-time", String(item.ts || "").slice(5, 16));
      const del = make("button", "memory-del", "×");
      del.type = "button";
      del.title = "删掉这条记忆";
      del.setAttribute("aria-label", "删掉这条记忆");
      del.addEventListener("click", async () => {
        del.disabled = true;
        try {
          await fetch(`/api/memory/${encodeURIComponent(item.id)}`, { method: "DELETE" });
          loadMemory();
        } catch (err) {
          del.disabled = false;
          showToast("删除失败，请重试");
        }
      });
      top.append(kind, scope, time, del);

      // 来源对话：默认收起，点开才去查。手工记的、会话已删的都照实说，不编内容
      const source = make("button", "memory-source", "来源对话");
      source.type = "button";
      const sourceBox = make("div", "memory-turns");
      sourceBox.hidden = true;
      source.addEventListener("click", async (event) => {
        event.stopPropagation();
        if (!sourceBox.hidden) {
          sourceBox.hidden = true;
          source.textContent = "来源对话";
          return;
        }
        sourceBox.hidden = false;
        source.textContent = "收起来源";
        if (sourceBox.dataset.loaded === "1") return;
        sourceBox.textContent = "读取中…";
        try {
          const res = await fetch(`/api/memory/${encodeURIComponent(item.id)}/turns`);
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.detail || `读取失败（HTTP ${res.status}）`);
          renderMemoryTurns(sourceBox, data.turns || []);
        } catch (err) {
          sourceBox.textContent = `读取失败：${errorText(err)}`;
        }
      });

      const foot = make("div", "memory-foot");
      foot.appendChild(source);

      card.append(top, make("p", "memory-text", item.text || ""), foot, sourceBox);
      list.appendChild(card);
    });
    memoryPaneEl.appendChild(list);
  }

  // 记忆的来源对话：一条记忆可能来自多轮，按时间顺序列出当时的一问一答
  function renderMemoryTurns(box, turns) {
    box.replaceChildren();
    box.dataset.loaded = "1";
    if (!turns.length) {
      box.appendChild(make("p", "memory-turn-note", "这条没有关联对话（可能是手工记的）。"));
      return;
    }
    turns.forEach((turn) => {
      const item = make("div", "memory-turn");
      if (turn.missing) {
        item.appendChild(make("p", "memory-turn-note", "原始对话已删除，只剩这条记忆。"));
      } else {
        item.append(
          make("p", "memory-turn-role", `用户 · ${String(turn.ts ? new Date(turn.ts * 1000).toLocaleString("zh-CN", { hour12: false }) : "").slice(5)}`),
          make("p", "memory-turn-text", turn.user || ""),
          make("p", "memory-turn-role", "助手"),
          make("p", "memory-turn-text", turn.assistant || ""),
        );
      }
      box.appendChild(item);
    });
  }

  // —— 用户画像：固定槽位的「名片」，每轮无条件注入，和按需召回的长期记忆分开看 ——
  async function loadProfile(box) {
    box.innerHTML = `
      <div class="drawer-loading">
        <div class="loading-caption"><span class="spinner"></span><span class="loading-text">正在读取画像…</span></div>
      </div>`;
    try {
      const res = await fetch("/api/profile");
      const payload = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(payload.detail || `读取失败（HTTP ${res.status}）`);
      renderProfile(box, payload);
    } catch (err) {
      box.innerHTML = `<div class="events-empty">画像读取失败：${errorText(err)}</div>`;
    }
  }

  function renderProfile(box, payload) {
    box.replaceChildren();
    const items = payload.items || [];
    const slots = payload.slots || [];
    const effective = items.filter((item) => item.effective);

    const saveValue = async (slot, value) => {
      const res = await fetch("/api/profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot, value }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `保存失败（HTTP ${res.status}）`);
      if (!data.ok) throw new Error(data.detail || "没有写入");
    };

    const head = make("div", "profile-head");
    const refresh = make("button", "memory-toggle", "重新分析这段对话");
    refresh.type = "button";
    refresh.title = "用当前会话最近的内容重新抽一次画像（会调模型）";
    refresh.addEventListener("click", async () => {
      if (!currentSessionId) {
        showToast("先在左侧选中一段对话");
        return;
      }
      refresh.disabled = true;
      refresh.textContent = "分析中…";
      try {
        const res = await fetch("/api/profile/refresh", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session_id: currentSessionId }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `分析失败（HTTP ${res.status}）`);
        showToast(data.saved && data.saved.length ? `新增 ${data.saved.length} 条画像` : "这段对话里没有新的画像信息");
        loadProfile(box);
      } catch (err) {
        showToast(errorText(err));
        refresh.disabled = false;
        refresh.textContent = "重新分析这段对话";
      }
    });
    head.append(
      make("span", "profile-title", "用户画像"),
      make("span", "profile-note", `${effective.length} 条生效 · 每轮注入`),
      refresh,
    );
    box.appendChild(head);

    // 直接给模型看到的那段原文：用户能核对「我的画像到底被塞成了什么样」
    const block = make("p", "profile-block", payload.block || "（还没有画像。对话几轮后会自动生成，也可以在下面直接加一条。）");
    box.appendChild(block);

    const form = make("form", "memory-form");
    const select = make("select", "memory-select");
    slots.forEach((slot) => {
      const node = make("option", "", slot.label);
      node.value = slot.key;
      select.appendChild(node);
    });
    const input = make("input", "memory-input");
    input.type = "text";
    input.placeholder = "写一句，例如：回答尽量先给结论，不要长篇分点";
    const save = make("button", "memory-submit", "设为生效");
    save.type = "submit";
    const row = make("div", "memory-form-row");
    row.append(select, save);
    form.append(input, row);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const value = input.value.trim();
      if (!value) return;
      save.disabled = true;
      try {
        await saveValue(select.value, value);
        input.value = "";
        loadProfile(box);
      } catch (err) {
        showToast(errorText(err));
      } finally {
        save.disabled = false;
      }
    });
    box.appendChild(form);

    if (!items.length) return;

    const list = make("div", "memory-list");
    items.forEach((item) => {
      const card = make("div", item.effective ? "memory-card" : "memory-card profile-card-muted");
      const top = make("div", "memory-top");
      top.append(make("span", "memory-kind", item.label || item.slot));
      if (!item.effective) top.append(make("span", "memory-scope", "历史"));
      top.append(make("span", "memory-time", String(item.ts || "").slice(5, 16)));

      const del = make("button", "memory-del", "×");
      del.type = "button";
      del.title = "删掉这条；删掉生效的那条会回到上一条";
      del.setAttribute("aria-label", "删掉这条画像");
      del.addEventListener("click", async () => {
        del.disabled = true;
        try {
          await fetch(`/api/profile/${encodeURIComponent(item.id)}`, { method: "DELETE" });
          loadProfile(box);
        } catch (err) {
          del.disabled = false;
          showToast("删除失败，请重试");
        }
      });
      top.appendChild(del);

      // 点一下就地改：写进去的是新的一条（生效），旧值自动沉为历史，可再用 × 回滚
      const value = make("p", "memory-text profile-value", item.value || "");
      value.title = "点一下改这条";
      value.addEventListener("click", () => {
        if (value.dataset.editing === "1") return;
        value.dataset.editing = "1";
        const editor = make("input", "profile-editor");
        editor.type = "text";
        editor.value = item.value || "";
        value.replaceWith(editor);
        editor.focus();
        editor.select();
        let done = false;
        const commit = async (keep) => {
          if (done) return;
          done = true;
          const next = editor.value.trim();
          if (!keep || !next || next === item.value) {
            loadProfile(box);
            return;
          }
          try {
            await saveValue(item.slot, next);
          } catch (err) {
            showToast(errorText(err));
          }
          loadProfile(box);
        };
        editor.addEventListener("keydown", (event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            commit(true);
          } else if (event.key === "Escape") {
            commit(false);
          }
        });
        editor.addEventListener("blur", () => commit(true));
      });

      card.append(top, value);
      list.appendChild(card);
    });
    box.appendChild(list);
  }

  // —— 数据预览：直接看清洗后的标准 CSV 内容，本地文件分页读取，不需要集群 ——
  const TYPE_LABELS = { numeric: "数值", date: "日期", text: "文本" };

  function renderPreviewLoading(text) {
    previewPaneEl.classList.remove("has-table");
    previewPaneEl.innerHTML = `
      <div class="drawer-loading" role="status" aria-live="polite">
        <div class="loading-caption"><span class="spinner" aria-hidden="true"></span><span class="loading-text"></span></div>
      </div>`;
    previewPaneEl.querySelector(".loading-text").textContent = text || "正在读取数据…";
  }

  // 数据集有哪些层可以看（CSV + ODS/DWD/DWS/ADS 各表），结果按数据集缓存
  async function loadLayers(dsId) {
    if (previewLayers.has(dsId)) return previewLayers.get(dsId);
    let items = [{ key: "csv", label: "清洗 CSV（合并结果）", kind: "file" }];
    try {
      const res = await fetch(`/api/datasets/${encodeURIComponent(dsId)}/layers`);
      const payload = await res.json().catch(() => ({}));
      if (res.ok && Array.isArray(payload.items) && payload.items.length) items = payload.items;
    } catch (err) {
      // 层清单拿不到时退回只看 CSV
    }
    previewLayers.set(dsId, items);
    return items;
  }

  function renderPreviewError(message, retry) {
    previewPaneEl.classList.remove("has-table");
    previewPaneEl.replaceChildren();
    const wrap = make("div", "drawer-error");
    wrap.setAttribute("role", "alert");
    wrap.append(make("h3", "", "数据预览读取失败"), make("p", "", message || "请稍后重试。"));
    const retryBtn = make("button", "retry-btn");
    retryBtn.type = "button";
    retryBtn.innerHTML = `${ICONS.refresh}<span>重新加载</span>`;
    retryBtn.addEventListener("click", retry);
    wrap.appendChild(retryBtn);
    previewPaneEl.appendChild(wrap);
  }

  function renderPreview(payload) {
    const columns = payload.columns || [];
    const types = payload.column_types || [];
    const rows = payload.rows || [];
    const { total, offset, limit } = payload;
    const hasMore = Boolean(payload.has_more);
    const layerKey = payload.layer || "csv";
    const dsId = payload.dataset.id;
    const layers = previewLayers.get(dsId) || [];
    previewPaneEl.replaceChildren();
    previewPaneEl.classList.add("has-table");

    const toolbar = make("div", "preview-toolbar");
    const left = make("div", "preview-toolbar-left");
    if (layers.length > 1) {
      const select = make("select", "preview-layer-select");
      select.setAttribute("aria-label", "选择要查看的数据层");
      layers.forEach((layer) => {
        const option = document.createElement("option");
        option.value = layer.key;
        option.textContent = layer.label;
        select.appendChild(option);
      });
      select.value = layerKey;
      select.addEventListener("change", () => {
        previewState.tableKey = select.value;
        loadPreview(dsId, 0, select.value);
      });
      left.appendChild(select);
    }
    left.appendChild(make("span", "preview-count",
      total === null || total === undefined
        ? `${columns.length} 列`
        : `${formatNumber(total)} 行 × ${columns.length} 列`));
    const note = layerKey === "csv" ? "清洗后的标准 CSV · 含来源文件列" : (payload.table || "");
    toolbar.append(left, make("span", "preview-note", note));

    const tableWrap = make("div", "preview-table-wrap");
    const table = make("table", "preview-table");
    const thead = document.createElement("thead");
    const headRow = document.createElement("tr");
    headRow.appendChild(make("th", "row-index", "#"));
    columns.forEach((name, index) => {
      const th = document.createElement("th");
      th.appendChild(make("span", "col-name", name));
      const type = types[index];
      if (type) th.appendChild(make("span", `col-type type-${type}`, TYPE_LABELS[type] || type));
      headRow.appendChild(th);
    });
    thead.appendChild(headRow);

    const tbody = document.createElement("tbody");
    rows.forEach((row, rowIndex) => {
      const tr = document.createElement("tr");
      tr.appendChild(make("td", "row-index", String(offset + rowIndex + 1)));
      columns.forEach((_, colIndex) => {
        const value = row[colIndex] ?? "";
        const td = make("td");
        if (value === "") {
          td.className = "cell-blank";
          td.textContent = "空";
        } else {
          td.textContent = value;
          if (value.length > 40) td.title = value;
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.append(thead, tbody);
    tableWrap.appendChild(table);

    const pager = make("div", "preview-pager");
    const prev = make("button", "pager-btn", "上一页");
    prev.type = "button";
    prev.disabled = offset <= 0;
    prev.addEventListener("click", () => loadPreview(dsId, Math.max(0, offset - limit), layerKey));
    let infoText;
    if (!rows.length) {
      infoText = offset > 0 ? "这一页没有数据了，回上一页看看" : "这张表是空的";
    } else if (total === null || total === undefined) {
      infoText = `第 ${formatNumber(offset + 1)}–${formatNumber(offset + rows.length)} 行 · 每页 ${limit} 行`;
    } else {
      infoText = `第 ${formatNumber(offset + 1)}–${formatNumber(offset + rows.length)} 行 / 共 ${formatNumber(total)} 行`;
    }
    const info = make("span", "pager-info", infoText);
    const next = make("button", "pager-btn", "下一页");
    next.type = "button";
    next.disabled = !hasMore;
    next.addEventListener("click", () => loadPreview(dsId, offset + limit, layerKey));
    pager.append(prev, info, next);

    previewPaneEl.append(toolbar, tableWrap, pager);
  }

  async function loadPreview(dsId, offset = 0, key = "") {
    if (!dsId) return;
    const tableKey = key || (previewState.dsId === dsId ? previewState.tableKey : "csv") || "csv";
    previewState = { ...previewState, dsId, offset, tableKey };
    const token = ++previewToken;
    const layers = await loadLayers(dsId);
    if (token !== previewToken) return;
    const cacheKey = `${dsId}:${tableKey}:${offset}`;
    const cached = previewCache.get(cacheKey);
    if (cached) {
      renderPreview(cached);
      return;
    }
    const layerLabel = (layers.find((layer) => layer.key === tableKey) || {}).label || "数据";
    renderPreviewLoading(tableKey === "csv" ? "正在读取 CSV 内容…" : `正在查询 ${layerLabel}…`);
    const startedAt = Date.now();
    const timer = window.setInterval(() => {
      if (tableKey === "csv") return;
      const el = previewPaneEl.querySelector(".loading-caption .loading-text");
      if (!el) return;
      const seconds = Math.floor((Date.now() - startedAt) / 1000);
      if (seconds >= 3) el.textContent = `正在查询 ${layerLabel}…已等待 ${seconds} 秒`;
    }, 1000);
    try {
      const res = await fetch(
        `/api/datasets/${encodeURIComponent(dsId)}/table-preview?key=${encodeURIComponent(tableKey)}&offset=${offset}&limit=${previewState.limit}`);
      const payload = await res.json().catch(() => ({}));
      if (token !== previewToken) return;
      if (!res.ok) throw new Error(payload.detail || `读取失败（HTTP ${res.status}）`);
      if (previewCache.size > 60) previewCache.clear(); // 翻页缓存设个上限，避免长会话越攒越多
      previewCache.set(cacheKey, payload);
      renderPreview(payload);
    } catch (err) {
      if (token !== previewToken) return;
      renderPreviewError(errorText(err), () => loadPreview(dsId, offset, tableKey));
    } finally {
      window.clearInterval(timer);
    }
  }

  function renderDrawerLoading() {
    chartsPaneEl.innerHTML = `
      <div class="drawer-loading" role="status" aria-live="polite">
        <div class="loading-caption"><span class="spinner" aria-hidden="true"></span><span class="loading-text">正在读取 ADS 结果并生成图表…</span></div>
        <div class="skeleton-row">${'<div class="skeleton skeleton-kpi"></div>'.repeat(6)}</div>
        <div class="skeleton-grid">
          <div class="skeleton skeleton-chart wide"></div>
          <div class="skeleton skeleton-chart"></div>
          <div class="skeleton skeleton-chart"></div>
        </div>
      </div>`;
  }

  // 首次出图要起 spark-sql，冷启动几十秒；把等待秒数显出来，避免看起来像卡死
  function showLoadingElapsed(startedAt) {
    const el = chartsPaneEl.querySelector(".loading-caption .loading-text");
    if (!el) return;
    const seconds = Math.floor((Date.now() - startedAt) / 1000);
    if (seconds >= 3) {
      el.textContent = `正在读取 ADS 结果并生成图表…已等待 ${seconds} 秒`;
    }
  }

  function renderDrawerError(message, retry) {
    chartsPaneEl.replaceChildren();
    const wrap = make("div", "drawer-error");
    wrap.setAttribute("role", "alert");
    const visual = make("div", "error-visual");
    visual.innerHTML = ICONS.alert;
    const title = make("h3", "", "图表暂时没有生成");
    const detail = make("p", "", message || "请稍后重试。");
    const retryBtn = make("button", "retry-btn");
    retryBtn.type = "button";
    retryBtn.innerHTML = `${ICONS.refresh}<span>重新加载</span>`;
    retryBtn.addEventListener("click", retry);
    wrap.append(visual, title, detail, retryBtn);
    chartsPaneEl.appendChild(wrap);
  }

  function renderDrawerNoCharts(payload) {
    chartsPaneEl.replaceChildren();
    const wrap = make("div", "drawer-empty");
    const visual = make("div", "empty-visual");
    visual.innerHTML = ICONS.emptyChart;
    const name = (payload.dataset && payload.dataset.name) || "当前数据集";
    wrap.append(
      visual,
      make("h3", "", "暂未生成可用图表"),
      make("p", "", `「${name}」已处理完成，但当前字段不足以绘制图表。可以换一份包含数值列或分类列的数据再试。`),
    );
    chartsPaneEl.appendChild(wrap);
  }

  function updateChartMeta(payload) {
    chartMetaEl.replaceChildren();
    const dataset = payload.dataset || {};
    const domain = dataset.domain && dataset.domain !== "auto" ? DOMAIN_LABELS[dataset.domain] || "通用" : "通用";
    const lineOne = make("span");
    lineOne.append(make("strong", "", domain));
    if (dataset.rows !== undefined && dataset.rows !== null) {
      lineOne.append(document.createTextNode(` · ${formatNumber(dataset.rows)} 行`));
    }
    chartMetaEl.appendChild(lineOne);
    if (payload.generated_at) {
      chartMetaEl.appendChild(make("span", "", `生成于 ${payload.generated_at}`));
    }
    chartMetaEl.hidden = false;
  }

  function formatAxisNumber(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return value;
    const abs = Math.abs(number);
    if (abs >= 10000) {
      const wan = number / 10000;
      return `${Number.isInteger(wan) ? wan.toFixed(0) : wan.toFixed(1)}万`;
    }
    return Number.isInteger(number) ? String(number) : String(Number(number.toFixed(2)));
  }

  function styleAxes(axis) {
    if (!axis) return;
    (Array.isArray(axis) ? axis : [axis]).forEach((item) => {
      if (!item) return;
      item.axisLabel = { ...(item.axisLabel || {}), color: "#8ea3c5" };
      // 大额数字用“万”缩写，窄卡片里的坐标刻度不会再挤成一团；百分比等已有 formatter 保持原样
      if (item.type === "value" && !item.axisLabel.formatter) item.axisLabel.formatter = formatAxisNumber;
      if (item.nameTextStyle) item.nameTextStyle = { ...item.nameTextStyle, color: "#7f93b6" };
      if (item.axisLine && item.axisLine.lineStyle) item.axisLine.lineStyle = { ...item.axisLine.lineStyle, color: "rgba(140,166,232,0.13)" };
      if (item.splitLine && item.splitLine.lineStyle) item.splitLine.lineStyle = { ...item.splitLine.lineStyle, color: "rgba(140,166,232,0.085)" };
    });
  }

  function applyChartTheme(option) {
    option.color = CHART_PALETTE;
    option.textStyle = { ...(option.textStyle || {}), color: "#8ea3c5", fontFamily: '"Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif' };
    styleAxes(option.xAxis);
    styleAxes(option.yAxis);
    if (option.tooltip) {
      option.tooltip.backgroundColor = "rgba(12, 23, 42, 0.97)";
      option.tooltip.borderColor = "rgba(143, 172, 240, 0.22)";
      option.tooltip.borderWidth = 1;
      option.tooltip.textStyle = { ...(option.tooltip.textStyle || {}), color: "#e8f0ff", fontSize: 12 };
      option.tooltip.extraCssText = "border-radius:12px;box-shadow:0 16px 40px -18px rgba(0,0,0,.85);padding:9px 11px;";
    }
    if (option.legend) option.legend.textStyle = { ...(option.legend.textStyle || {}), color: "#94a9cb" };
    const series = Array.isArray(option.series) ? option.series : option.series ? [option.series] : [];
    if (option.grid && !Array.isArray(option.grid)) {
      const xAxis = Array.isArray(option.xAxis) ? option.xAxis[0] : option.xAxis;
      const yAxis = Array.isArray(option.yAxis) ? option.yAxis[0] : option.yAxis;
      const isHorizontalBar = xAxis && yAxis && xAxis.type === "value" && yAxis.type === "category" && series.some((item) => item && item.type === "bar");
      if (isHorizontalBar) option.grid = { ...option.grid, right: Math.max(Number(option.grid.right) || 0, 66) };
    }
    series.forEach((item) => {
      if (!item) return;
      if (item.type === "pie") {
        item.color = item.color ? CHART_PALETTE : item.color;
        item.itemStyle = { ...(item.itemStyle || {}), borderColor: "#0e192d", borderWidth: 2 };
        if (item.label) item.label = { ...item.label, color: "#99add0" };
      }
      if (item.label && item.type !== "pie" && item.label.color === "#8b93a1") item.label.color = "#9aadcd";
    });
  }

  function renderCharts(payload, token) {
    disposeCharts();
    chartsPaneEl.replaceChildren();
    const pending = [];

    const kpis = Array.isArray(payload.kpis) ? payload.kpis : [];
    if (kpis.length) {
      const grid = make("div", "kpi-grid");
      kpis.forEach((kpi) => {
        const card = make("div", "kpi");
        card.append(make("span", "kpi-label", kpi.label ?? ""), make("strong", "kpi-value", kpi.value ?? "—"));
        grid.appendChild(card);
      });
      chartsPaneEl.appendChild(grid);
    }

    const charts = Array.isArray(payload.charts) ? payload.charts : [];
    if (!charts.length) {
      renderDrawerNoCharts(payload);
      return;
    }

    const chartType = (chart) => {
      const series = chart && chart.option ? chart.option.series : [];
      return (Array.isArray(series) ? series : [series]).map((item) => item && item.type);
    };
    // Bento 布局：让趋势/热力图或质量总览占满一行；末尾如果剩奇数张，就把最后一张也放宽，避免落单。
    const typeInfo = charts.map((chart) => chartType(chart));
    const wideIndexes = new Set();
    const firstWide = charts.findIndex((chart, index) => chart.id === "quality" || ["heatmap", "boxplot", "line"].some((kind) => typeInfo[index].includes(kind)));
    const hasLine = typeInfo.some((types) => types.includes("line"));
    const hasStructural = typeInfo.some((types) => types.includes("heatmap") || types.includes("boxplot"));
    if (charts.length >= 3 && firstWide >= 0) {
      wideIndexes.add(firstWide);
      const trailing = charts.length - 1 - firstWide;
      if (trailing % 2 === 1) wideIndexes.add(charts.length - 1);
    }
    // 通用四图没有趋势线，2 × 2 的均衡网格比“一宽三窄”更耐看
    if (charts.length === 4 && !hasLine && !hasStructural) wideIndexes.clear();

    const grid = make("div", "charts-grid");
    charts.forEach((chart, index) => {
      const types = typeInfo[index];
      const wide = wideIndexes.has(index);
      const card = make("div", `chart-card${wide ? " wide" : ""}`);
      const head = make("div", "chart-head");
      head.append(
        make("span", "chart-index", String(index + 1).padStart(2, "0")),
        make("h3", "chart-title", chart.title || `图表 ${index + 1}`),
      );
      const plot = make("div", "chart-plot");
      const baseHeight = Number(chart.height) > 0 ? Number(chart.height) : 280;
      plot.style.height = `${baseHeight + (wide && types.includes("line") ? 28 : 0)}px`;
      card.append(head, plot);
      grid.appendChild(card);
      pending.push({ chart, plot });
    });
    chartsPaneEl.appendChild(grid);
    chartsPaneEl.scrollTop = 0;

    // 等布局完成再初始化，否则容器宽度为 0，图会画成空白
    window.requestAnimationFrame(() => {
      if (!drawerOpen || token !== chartLoadToken) return;
      pending.forEach(({ chart, plot }) => {
        if (!plot.isConnected || !window.echarts) return;
        try {
          const option = JSON.parse(JSON.stringify(chart.option || {}));
          applyChartTheme(option);
          const instance = window.echarts.init(plot, null, { renderer: "canvas" });
          instance.setOption(option, true);
          chartInstances.push(instance);
        } catch (err) {
          plot.replaceChildren(make("p", "drawer-empty", `图表渲染失败：${errorText(err)}`));
        }
      });
    });
  }

  async function loadCharts(dsId) {
    if (!dsId) return;
    const token = ++chartLoadToken;
    if (chartAbort) chartAbort.abort(); // 上一个请求还没回来就取消掉，避免后端堆一串重复计算
    const controller = new AbortController();
    chartAbort = controller;
    const startedAt = Date.now();
    const timer = window.setInterval(() => showLoadingElapsed(startedAt), 1000);
    disposeCharts();
    clearChartMeta();
    chartsPaneEl.setAttribute("aria-busy", "true");
    renderDrawerLoading();

    try {
      const res = await fetch(`/api/datasets/${encodeURIComponent(dsId)}/charts`, {
        signal: controller.signal,
      });
      const payload = await res.json().catch(() => ({}));
      if (token !== chartLoadToken) return;
      if (!res.ok) throw new Error(payload.detail || `出图失败（HTTP ${res.status}）`);
      chartsLoadedFor = dsId;
      if (!payload.charts || !payload.charts.length) {
        renderDrawerNoCharts(payload);
        updateChartMeta(payload);
        return;
      }
      renderCharts(payload, token);
      updateChartMeta(payload);
    } catch (err) {
      if (token !== chartLoadToken || (err && err.name === "AbortError")) return;
      clearChartMeta();
      renderDrawerError(errorText(err), () => loadCharts(dsId));
    } finally {
      window.clearInterval(timer);
      if (chartAbort === controller) chartAbort = null;
      if (token === chartLoadToken) chartsPaneEl.removeAttribute("aria-busy");
    }
  }

  // 进入某个数据集的会话：数据集切换后按当前视图加载对应内容
  function openSession(dsId) {
    if (!dsId) return;
    activeDatasetId = dsId;
    drawerDatasetsEl.value = dsId;
    if (chartsLoadedFor !== dsId) clearChartMeta();
    viewTabsEl.hidden = false;
    setView(activeView);
  }

  async function openDrawer(dsId, view = "preview") {
    activeView = ["charts", "events", "memory"].includes(view) ? view : "preview";
    setDrawerOpen(true);
    const requested = dsId || null;
    const refreshed = await refreshDatasets();
    if (refreshed === null || !drawerOpen) return;

    const target = completedDatasets.find((dataset) => dataset.id === requested) ||
      completedDatasets[0];
    if (!target) {
      renderDrawerEmpty();
      return;
    }
    openSession(target.id);
  }

  viewTabsEl.addEventListener("click", (event) => {
    const tab = event.target.closest(".view-tab");
    if (tab) setView(tab.dataset.view);
  });
  chartsTabEl.addEventListener("click", () => openDrawer(null, "charts"));
  drawerCloseEl.addEventListener("click", closeDrawer);
  drawerBackdropEl.addEventListener("click", closeDrawer);
  drawerDatasetsEl.addEventListener("change", () => openSession(drawerDatasetsEl.value));

  window.addEventListener("resize", () => {
    if (resizeFrame) window.cancelAnimationFrame(resizeFrame);
    resizeFrame = window.requestAnimationFrame(() => {
      resizeFrame = 0;
      chartInstances.forEach((chart) => {
        if (chart && !chart.isDisposed()) chart.resize();
      });
    });
  });

  // —— 集群状态：后端启动时已在后台唤醒 WSL 并拉起 Hadoop，这里只负责显示 ——
  const CLUSTER_TEXT = {
    idle: "环境检查中",
    booting: "集群启动中",
    ready: "集群就绪",
    failed: "集群离线",
  };
  const CLUSTER_STATES = ["idle", "booting", "ready", "failed"];

  async function pollCluster() {
    let delay = 15000;
    try {
      const res = await fetch("/api/cluster/status");
      if (!res.ok) throw new Error("状态查询失败");
      const data = await res.json();
      const state = CLUSTER_TEXT[data.state] ? data.state : "idle";
      clusterTextEl.textContent = CLUSTER_TEXT[state];
      clusterStatusEl.title = data.message || CLUSTER_TEXT[state];
      clusterStatusEl.classList.remove(...CLUSTER_STATES);
      clusterStatusEl.classList.add(state);
      if (state !== "ready") delay = 2500; // 启动中盯紧一点，起来之后降频
    } catch (err) {
      clusterStatusEl.title = `集群状态查询失败：${errorText(err)}`;
      clusterStatusEl.classList.remove(...CLUSTER_STATES);
      clusterStatusEl.classList.add("idle");
      clusterTextEl.textContent = "状态未知";
      delay = 5000;
    }
    window.setTimeout(pollCluster, delay);
  }

  // —— 初始化 ——
  renderDomains();
  syncUploadControls();
  autoResizeInput();
  loadSessions();
  renderSessionList();
  // 默认停在主界面：会话记录只在侧边栏列出，点某个会话才进入对应历史
  try { setSidebarCollapsed(window.localStorage.getItem(SIDEBAR_KEY) === "1"); } catch (err) { /* 忽略 */ }
  refreshDatasets();
  pollCluster();
  inputEl.focus({ preventScroll: true });
})();
