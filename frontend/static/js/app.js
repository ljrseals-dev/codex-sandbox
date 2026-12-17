(() => {
  const $ = (sel) => document.querySelector(sel);
  const chat = $("#chat");
  const input = $("#input");
  const form = $("#composer");
  const btnSend = $("#btn-send");
  const btnKill = $("#btn-kill");
  const btnNew = $("#btn-new");
  const sessionList = $("#session-list");
  const modelLabel = $("#model-label");
  const allowExec = $("#allow-exec");
  const welcome = $("#welcome");

  let ws = null;
  let sessionId = null;
  let running = false;
  let sessions = []; // {id, title}

  // ── WebSocket ──────────────────────────────────────────────────────────
  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    ws = new WebSocket(`${proto}://${location.host}/ws/chat`);
    ws.onopen = () => console.log("[ws] open");
    ws.onclose = () => {
      console.log("[ws] closed – reconnecting in 2s");
      setTimeout(connect, 2000);
    };
    ws.onerror = (e) => console.warn("[ws] error", e);
    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        handleEvent(msg);
      } catch (e) {
        console.warn("bad event", e);
      }
    };
  }

  function handleEvent(msg) {
    const { type, data } = msg;
    switch (type) {
      case "session":
        sessionId = data.session_id;
        addSession(sessionId, data.workspace || sessionId);
        break;
      case "turn_start":
        break;
      case "message_delta":
        appendAssistantText(data.text || "", data.final);
        break;
      case "tool_call":
        appendToolCard(data.id, data.name, data.arguments, null);
        break;
      case "tool_result":
        updateToolCard(data.id, data.ok, data.result);
        break;
      case "final":
        setRunning(false);
        if (data.message && !data.message.includes?.("…")) {
          // already streamed in most cases
        }
        appendStatus(`done · ${data.stop_reason} · turns=${data.turns} · tools=${data.tool_calls}`);
        break;
      case "error":
        setRunning(false);
        appendStatus("error: " + (data.message || "unknown"), true);
        break;
      case "status":
        if (data.stop_reason === "cancelled") {
          setRunning(false);
          appendStatus("session killed");
        }
        break;
    }
  }

  // ── UI helpers ─────────────────────────────────────────────────────────
  function hideWelcome() {
    if (welcome) welcome.style.display = "none";
  }

  function addMsg(role, html) {
    hideWelcome();
    const div = document.createElement("div");
    div.className = `msg ${role}`;
    const av = role === "user" ? "U" : "C";
    div.innerHTML = `<div class="avatar">${av}</div><div class="body">${html}</div>`;
    chat.appendChild(div);
    chat.scrollTop = chat.scrollHeight;
    return div.querySelector(".body");
  }

  let currentAssistantBody = null;

  function appendAssistantText(text, isFinal) {
    if (!currentAssistantBody) {
      currentAssistantBody = addMsg("assistant", "");
    }
    // naive markdown-ish: escape then light code fence support
    currentAssistantBody.innerHTML = renderMarkdown(
      (currentAssistantBody.dataset.raw || "") + text
    );
    currentAssistantBody.dataset.raw =
      (currentAssistantBody.dataset.raw || "") + text;
    chat.scrollTop = chat.scrollHeight;
    if (isFinal) currentAssistantBody = null;
  }

  function renderMarkdown(src) {
    // very small subset: ``` fences and inline `code`
    let html = escapeHtml(src);
    html = html.replace(/```(\w*)\n([\s\S]*?)```/g, (_, lang, code) => {
      return `<pre><code class="lang-${lang}">${code}</code></pre>`;
    });
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    html = html.replace(/\n/g, "<br>");
    return html;
  }

  function escapeHtml(s) {
    return s
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  const toolCards = {};

  function appendToolCard(id, name, args, result) {
    hideWelcome();
    if (!currentAssistantBody) {
      currentAssistantBody = addMsg("assistant", "");
    }
    const card = document.createElement("div");
    card.className = "tool-card";
    card.dataset.id = id;
    card.innerHTML = `
      <div class="head">
        <span class="name">${escapeHtml(name)}</span>
        <span class="badge">…</span>
      </div>
      <pre class="args">${escapeHtml(JSON.stringify(args, null, 2))}</pre>
      <pre class="result" style="display:none"></pre>
    `;
    currentAssistantBody.appendChild(card);
    toolCards[id] = card;
    chat.scrollTop = chat.scrollHeight;
  }

  function updateToolCard(id, ok, result) {
    const card = toolCards[id];
    if (!card) return;
    const badge = card.querySelector(".badge");
    badge.textContent = ok ? "ok" : "err";
    badge.className = "badge " + (ok ? "ok" : "err");
    const pre = card.querySelector(".result");
    pre.style.display = "block";
    pre.textContent = result || "";
    chat.scrollTop = chat.scrollHeight;
  }

  function appendStatus(text, isError) {
    const div = document.createElement("div");
    div.className = "status-line";
    if (isError) div.style.color = "var(--danger)";
    div.textContent = text;
    chat.appendChild(div);
    chat.scrollTop = chat.scrollHeight;
  }

  function setRunning(v) {
    running = v;
    btnSend.disabled = v;
    btnKill.disabled = !v;
    input.disabled = v;
  }

  function addSession(id, title) {
    if (sessions.find((s) => s.id === id)) return;
    sessions.unshift({ id, title: title.slice(0, 48) });
    renderSessions();
  }

  function renderSessions() {
    sessionList.innerHTML = "";
    sessions.forEach((s) => {
      const el = document.createElement("div");
      el.className = "session-item" + (s.id === sessionId ? " active" : "");
      el.textContent = s.title;
      el.onclick = () => {
        sessionId = s.id;
        renderSessions();
      };
      sessionList.appendChild(el);
    });
  }

  // ── Actions ────────────────────────────────────────────────────────────
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || running || !ws || ws.readyState !== 1) return;
    addMsg("user", escapeHtml(text).replace(/\n/g, "<br>"));
    currentAssistantBody = null;
    setRunning(true);
    ws.send(
      JSON.stringify({
        type: "chat",
        message: text,
        session_id: sessionId,
        allow_exec: allowExec.checked,
      })
    );
    input.value = "";
    input.style.height = "auto";
  });

  btnKill.addEventListener("click", () => {
    if (!ws || !sessionId) return;
    ws.send(JSON.stringify({ type: "kill", session_id: sessionId }));
  });

  btnNew.addEventListener("click", () => {
    sessionId = null;
    currentAssistantBody = null;
    chat.innerHTML = "";
    if (welcome) {
      chat.appendChild(welcome);
      welcome.style.display = "";
    }
    renderSessions();
  });

  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 200) + "px";
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      form.requestSubmit();
    }
  });

  // ── Boot ───────────────────────────────────────────────────────────────
  fetch("/api/config")
    .then((r) => r.json())
    .then((c) => {
      modelLabel.textContent = `model: ${c.model}`;
      allowExec.checked = !!c.allow_exec;
    })
    .catch(() => {});

  connect();
})();
