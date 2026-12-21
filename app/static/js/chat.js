/* Avtive Assistant – chat widget controller. */
(() => {
  "use strict";
  const root = document.querySelector("[data-chat]");
  if (!root || !window.Avtive) return;
  const { api, $, $$ } = window.Avtive;
  const log = $("[data-chat-log]", root), quick = $("[data-chat-quick]", root);
  const form = $("[data-chat-form]", root), input = $("[data-chat-text]", root), send = $("[data-chat-send]", root);
  const panel = $("#chat-panel"), toggle = $("[data-chat-toggle]", root);
  const MARK = document.querySelector('link[rel="icon"]')?.href || "";
  const KEY = "avtive.chat.v1";

  const store = {
    get() { try { return JSON.parse(sessionStorage.getItem(KEY)) || null; } catch { return null; } },
    set(v) { try { sessionStorage.setItem(KEY, JSON.stringify(v)); } catch { /* storage unavailable */ } },
    clear() { try { sessionStorage.removeItem(KEY); } catch { /* ignore */ } },
  };
  let state = store.get() || { sessionId: null, history: [], quick: [] };
  let busy = false;

  const svg = (name) => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
  const escapeHtml = (s) => s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  /** Safe formatting: escape everything, then allow **bold** only. */
  const format = (text) => escapeHtml(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  const timeNow = () => new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  const safeUrl = (u) => /^(\/(?!\/)|https:\/\/|mailto:|tel:)/.test(u) ? u : "#";

  function renderMessage(m, animate = true) {
    const row = document.createElement("div");
    row.className = `msg ${m.sender}`;
    if (!animate) row.style.animation = "none";
    const wrap = document.createElement("div");
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.innerHTML = format(m.text);
    if (m.actions?.length) {
      const acts = document.createElement("div");
      acts.className = "bubble-actions";
      m.actions.forEach((a) => {
        const link = document.createElement("a");
        link.href = safeUrl(a.url);
        link.innerHTML = `${escapeHtml(a.label)} ${svg(a.url.includes("wa.me") ? "whatsapp" : "arrow")}`;
        if (a.external) { link.target = "_blank"; link.rel = "noopener"; }
        acts.append(link);
      });
      bubble.append(acts);
    }
    wrap.append(bubble);
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.textContent = m.time || "";
    if (m.sender === "bot" && m.messageId) {
      ["up", "down"].forEach((dir) => {
        const b = document.createElement("button");
        b.type = "button"; b.className = "fb";
        b.setAttribute("aria-label", dir === "up" ? "Helpful" : "Not helpful");
        b.setAttribute("aria-pressed", String(m.feedback === dir));
        b.innerHTML = svg(`thumb-${dir}`);
        b.addEventListener("click", () => sendFeedback(m, dir, meta));
        meta.append(b);
      });
    }
    wrap.append(meta);
    if (m.sender === "bot") {
      const av = document.createElement("span");
      av.className = "msg-avatar";
      av.innerHTML = `<img src="${MARK}" alt="">`;
      row.append(av);
    }
    row.append(wrap);
    log.append(row);
    log.scrollTop = log.scrollHeight;
  }

  function renderQuick(items = []) {
    quick.replaceChildren();
    items.forEach((label) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "quick"; b.textContent = label;
      b.addEventListener("click", () => submit(label));
      quick.append(b);
    });
  }

  function typing(on) {
    $(".typing-row", log)?.remove();
    if (!on) return;
    const row = document.createElement("div");
    row.className = "msg bot typing-row";
    row.innerHTML = `<span class="msg-avatar"><img src="${MARK}" alt=""></span><div class="bubble typing" aria-label="Assistant is typing"><i></i><i></i><i></i></div>`;
    log.append(row); log.scrollTop = log.scrollHeight;
  }

  function addBot(reply, messageId) {
    const m = { sender: "bot", text: reply.text, actions: reply.actions || [], time: timeNow(), messageId };
    state.history.push(m); state.quick = reply.quick_replies || [];
    store.set(state);
    renderMessage(m); renderQuick(state.quick);
    requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; });
    const auto = (reply.actions || []).find((a) => a.auto);
    if (auto) setTimeout(() => { window.location.href = safeUrl(auto.url); }, 700);
  }

  async function ensureSession() {
    if (state.sessionId) return;
    const data = await api("/api/chat/session", { json: {} });
    const fresh = !state.history.length;
    state.sessionId = data.session_id;
    if (fresh) addBot(data.reply); else store.set(state);
  }

  async function submit(text) {
    text = (text || "").trim();
    if (!text || busy) return;
    busy = true; send.disabled = true; renderQuick([]);
    const m = { sender: "user", text, time: timeNow() };
    state.history.push(m); store.set(state); renderMessage(m);
    input.value = "";
    typing(true);
    const started = Date.now();
    try {
      await ensureSession();
      const data = await api("/api/chat/message", { json: { session_id: state.sessionId, message: text } });
      await new Promise((r) => setTimeout(r, Math.max(0, 450 - (Date.now() - started))));
      typing(false); addBot(data.reply, data.message_id);
    } catch (err) {
      typing(false);
      if (err.status === 404) { state.sessionId = null; store.set(state); }
      addBot({ text: err.message || "Sorry, I couldn't reach the server. Please try again.", quick_replies: [text.slice(0, 40)] });
    } finally { busy = false; send.disabled = !input.value.trim(); input.focus(); }
  }

  async function sendFeedback(m, dir, meta) {
    m.feedback = dir; store.set(state);
    $$(".fb", meta).forEach((b) => b.setAttribute("aria-pressed", String(b.getAttribute("aria-label") === (dir === "up" ? "Helpful" : "Not helpful"))));
    try {
      await api("/api/chat/feedback", { json: { session_id: state.sessionId, message_id: m.messageId, helpful: dir === "up" } });
      window.Avtive.toast("Thanks for the feedback!");
    } catch { /* feedback is best-effort */ }
  }

  function open(prompt) {
    root.classList.add("is-open", "seen");
    panel.setAttribute("aria-hidden", "false");
    toggle.setAttribute("aria-expanded", "true");
    $("[data-chat-nudge]", root).hidden = true;
    try { localStorage.setItem("avtive.chat.seen", "1"); } catch { /* ignore */ }
    if (!log.children.length) {
      if (state.history.length) { state.history.forEach((m) => renderMessage(m, false)); renderQuick(state.quick); requestAnimationFrame(() => { log.scrollTop = log.scrollHeight; }); }
      else ensureSession().catch((err) => addBot({ text: err.message, quick_replies: [] }));
    }
    if (prompt) submit(prompt);
    setTimeout(() => input.focus(), 120);
  }
  function close() {
    root.classList.remove("is-open");
    panel.setAttribute("aria-hidden", "true");
    toggle.setAttribute("aria-expanded", "false");
    toggle.focus();
  }

  toggle.addEventListener("click", () => (root.classList.contains("is-open") ? close() : open()));
  $("[data-chat-close]", root).addEventListener("click", close);
  $("[data-chat-restart]", root).addEventListener("click", () => {
    store.clear(); state = { sessionId: null, history: [], quick: [] };
    log.replaceChildren(); renderQuick([]);
    ensureSession().catch((err) => addBot({ text: err.message }));
  });
  form.addEventListener("submit", (e) => { e.preventDefault(); submit(input.value); });
  input.addEventListener("input", () => { send.disabled = !input.value.trim() || busy; });
  send.disabled = true;
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && root.classList.contains("is-open")) close(); });
  $$("[data-open-chat]").forEach((b) => b.addEventListener("click", () => open(b.dataset.chatPrompt)));

  // Gentle one-time nudge.
  let seen = false;
  try { seen = !!localStorage.getItem("avtive.chat.seen"); } catch { /* ignore */ }
  if (seen) root.classList.add("seen");
  else setTimeout(() => { if (!root.classList.contains("is-open")) $("[data-chat-nudge]", root).hidden = false; }, 5000);
  $("[data-chat-nudge-close]", root).addEventListener("click", () => {
    $("[data-chat-nudge]", root).hidden = true; root.classList.add("seen");
    try { localStorage.setItem("avtive.chat.seen", "1"); } catch { /* ignore */ }
  });

  window.AvtiveChat = { open, close };
})();
