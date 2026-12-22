/* CineAgent frontend: reads the SSE stream from POST /api/query and renders
   each agent step (LLM call, tool call, tool result, answer, error) as a card. */

const queryEl = document.getElementById("query");
const askBtn = document.getElementById("ask");
const clearBtn = document.getElementById("clear");
const statusEl = document.getElementById("status");
const stepsEl = document.getElementById("steps");
const runMetaEl = document.getElementById("run-meta");
const chipsEl = document.getElementById("chips");

let sessionId = newSessionId();
let running = false;

function newSessionId() {
  return "s_" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
}

function now() {
  return new Date().toLocaleTimeString();
}

function clearSteps() {
  stepsEl.innerHTML = "";
  runMetaEl.textContent = "";
}

function setStatus(text, isRunning) {
  statusEl.textContent = text;
  statusEl.classList.toggle("running", !!isRunning);
}

function scrollToLatest() {
  stepsEl.scrollTop = stepsEl.scrollHeight;
}

function card(className, headHtml) {
  const el = document.createElement("div");
  el.className = "step-card " + className;
  el.innerHTML =
    `<div class="step-head">${headHtml}<span class="time">${now()}</span></div>`;
  stepsEl.appendChild(el);
  scrollToLatest();
  return el;
}

function escapeHtml(s) {
  return String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function pretty(obj) {
  try {
    return JSON.stringify(obj, null, 2);
  } catch {
    return String(obj);
  }
}

function addDetails(cardEl, label, text) {
  const details = document.createElement("details");
  details.innerHTML = `<summary>${escapeHtml(label)}</summary><pre>${escapeHtml(text)}</pre>`;
  cardEl.appendChild(details);
  scrollToLatest();
}

function handleEvent(ev) {
  switch (ev.type) {
    case "start": {
      runMetaEl.textContent = `run ${ev.run_id}`;
      break;
    }
    case "llm_call": {
      const el = card(
        "llm",
        `<span class="badge">LLM call #${ev.iteration}</span><span>reasoning</span>`
      );
      addDetails(el, "LLM response (raw JSON)", ev.response);
      break;
    }
    case "tool_call": {
      const el = card(
        "tool",
        `<span>tool call</span><span class="tool-name">${escapeHtml(ev.tool)}</span>`
      );
      const kv = document.createElement("div");
      kv.className = "kv";
      kv.textContent = "arguments: " + pretty(ev.arguments);
      el.appendChild(kv);
      scrollToLatest();
      break;
    }
    case "tool_result": {
      const el = card(
        "result",
        `<span>tool result</span><span class="tool-name">${escapeHtml(ev.tool)}</span>`
      );
      addDetails(el, "result (JSON)", ev.result);
      break;
    }
    case "answer": {
      const el = card("answer", `<span>final answer</span>`);
      const text = document.createElement("div");
      text.className = "answer-text";
      text.textContent = ev.text;
      el.appendChild(text);
      scrollToLatest();
      break;
    }
    case "parse_retry": {
      const el = card("note", `<span>retry</span>`);
      const text = document.createElement("div");
      text.className = "muted";
      text.textContent = ev.message;
      el.appendChild(text);
      scrollToLatest();
      break;
    }
    case "error": {
      const el = card("error", `<span>error</span>`);
      const text = document.createElement("div");
      text.className = "error-text";
      text.textContent = ev.message;
      el.appendChild(text);
      scrollToLatest();
      break;
    }
  }
}

async function ask() {
  const query = queryEl.value.trim();
  if (!query || running) return;

  running = true;
  askBtn.disabled = true;
  clearSteps();
  setStatus("agent running…", true);

  const userCard = card("note", `<span>your query</span>`);
  const text = document.createElement("div");
  text.className = "kv";
  text.textContent = query;
  userCard.appendChild(text);
  scrollToLatest();

  try {
    const res = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, session_id: sessionId }),
    });

    if (!res.ok || !res.body) {
      throw new Error(`Server error (${res.status})`);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let sawAnswer = false;

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop();
      for (const part of parts) {
        if (!part.startsWith("data:")) continue;
        const json = part.slice(5).trim();
        if (!json) continue;
        let ev;
        try {
          ev = JSON.parse(json);
        } catch {
          continue;
        }
        if (ev.type === "answer") sawAnswer = true;
        handleEvent(ev);
      }
    }

    setStatus(sawAnswer ? "done" : "finished with errors", false);
  } catch (err) {
    handleEvent({ type: "error", message: String(err) || "Request failed" });
    setStatus("failed", false);
  } finally {
    running = false;
    askBtn.disabled = false;
    queryEl.focus();
  }
}

function newConversation() {
  if (running) return;
  sessionId = newSessionId();
  clearSteps();
  queryEl.value = "";
  setStatus("new conversation", false);
  queryEl.focus();
}

askBtn.addEventListener("click", ask);
clearBtn.addEventListener("click", newConversation);

queryEl.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
    e.preventDefault();
    ask();
  }
});

chipsEl.addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip || running) return;
  queryEl.value = chip.textContent.trim();
  queryEl.focus();
});

// ---- dark mode toggle (theme applied pre-paint by the inline head script) ----
const themeToggleEl = document.getElementById("theme-toggle");

themeToggleEl.addEventListener("click", () => {
  const root = document.documentElement;
  const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
  root.setAttribute("data-theme", next);
  try {
    localStorage.setItem("theme", next);
  } catch (e) { /* storage unavailable — theme still applies for this page */ }
});

// Follow OS theme changes live until the user picks a theme explicitly.
try {
  if (!localStorage.getItem("theme")) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
      document.documentElement.setAttribute("data-theme", e.matches ? "dark" : "light");
    });
  }
} catch (e) { /* ignore */ }

// Warn before losing an in-flight run.
window.addEventListener("beforeunload", (e) => {
  if (running) {
    e.preventDefault();
    e.returnValue = "";
  }
});
