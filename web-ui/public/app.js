"use strict";

// All server text is inserted with textContent, never as HTML.
const $ = (selector) => document.querySelector(selector);
let session = JSON.parse(sessionStorage.getItem("session") || "null");
let receiptId = null;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, { method = "GET", body, headers = {} } = {}) {
  if (session) headers.Authorization = `Bearer ${session.token}`;
  if (body) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api/v1${path}`, {
    method, headers, body: body && JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && session) signOut();
  if (!response.ok) {
    const detail = typeof data.detail === "string"
      ? data.detail : `request failed (${response.status})`;
    throw new Error(detail);
  }
  return data;
}

function showError(error) {
  $("#error").textContent = error.message;
  $("#error").hidden = false;
}

async function guarded(button, action) {
  if (button) button.disabled = true;
  $("#error").hidden = true;
  try {
    await action();
  } catch (error) {
    showError(error);
  } finally {
    if (button) button.disabled = false;
  }
}

function on(selector, eventName, action) {
  $(selector).addEventListener(eventName, (event) => {
    event.preventDefault();
    const button = event.submitter || (event.target.tagName === "BUTTON" ? event.target : null);
    guarded(button, () => action(event));
  });
}

function signOut() {
  session = null;
  sessionStorage.removeItem("session");
  render();
}

async function render() {
  $("#login-panel").hidden = Boolean(session);
  $("#app").hidden = !session;
  $("#who").hidden = !session;
  if (!session) {
    $("#answer-panel").hidden = true;
    $("#lookup-result").replaceChildren();
    return;
  }
  $("#who span").textContent = `Signed in as ${session.username} (${session.role})`;
  $("#review-panel").hidden = session.role !== "reviewer";
  await loadVersions();
  if (session.role === "reviewer") await loadQueue();
}

async function loadVersions() {
  const versions = (await api("/versions")).filter((v) => v.status === "published");
  const options = [new Option("Current", "")];
  for (const v of versions) {
    options.push(new Option(
      `${v.tag} (as of ${v.asOf})${v.current ? " - current" : ""}`, v.tag));
  }
  const select = $("#versions");
  const chosen = select.value;
  select.replaceChildren(...options);
  select.value = options.some((o) => o.value === chosen) ? chosen : "";
}

function showReport(container, report) {
  const list = el("ul");
  for (const check of report.checks) {
    const item = el("li");
    item.append(
      el("strong", `${check.status} `, check.status),
      document.createTextNode(`${check.name}: ${check.detail}`),
    );
    list.append(item);
  }
  container.replaceChildren(el("p", `Verdict: ${report.verdict}`, report.verdict), list);
}

on("#login-form", "submit", async (event) => {
  const form = new FormData(event.target);
  const username = form.get("username");
  const result = await api("/auth/login", {
    method: "POST", body: { username, password: form.get("password") },
  });
  event.target.reset();
  session = { token: result.token, role: result.role, username };
  sessionStorage.setItem("session", JSON.stringify(session));
  await render();
});

$("#logout").addEventListener("click", signOut);

on("#ask-form", "submit", async (event) => {
  const form = new FormData(event.target);
  const result = await api("/ask", {
    method: "POST",
    body: {
      question: form.get("question"),
      sector: form.get("sector"),
      asOf: form.get("asOf") || null,
    },
  });
  receiptId = result.receipt.receiptId;
  $("#answer-panel").hidden = false;
  $("#answer-meta").textContent =
    `Corpus ${result.version.tag} (commit ${result.version.commit.slice(0, 10)}), ` +
    `mode: ${result.mode}`;
  $("#answer").textContent = result.answer;
  $("#citations").replaceChildren(...result.citations.map((c) => {
    const item = el("li");
    item.append(
      el("strong", `${c.instrument}, section ${c.provisionKey.slice(1)}: ${c.title}`),
      el("div", `${c.docPath}, effective ${c.effectiveDate}`, "meta"),
      el("blockquote", c.body),
    );
    return item;
  }));
  $("#receipt-id").textContent = receiptId;
  $("#verification").replaceChildren();
  $("#challenge-result").textContent = "";
  await loadVersions();
});

on("#verify", "click", async () => {
  showReport($("#verification"), await api(`/receipts/${receiptId}/verify`));
});

on("#lookup-form", "submit", async (event) => {
  const id = new FormData(event.target).get("id").trim();
  $("#lookup-result").replaceChildren();
  showReport($("#lookup-result"), await api(`/receipts/${encodeURIComponent(id)}/verify`));
});

on("#challenge-form", "submit", async (event) => {
  const challenge = await api("/challenges", {
    method: "POST",
    headers: { "Idempotency-Key": `challenge-${receiptId}` },
    body: { receiptId, reason: new FormData(event.target).get("reason") },
  });
  event.target.reset();
  $("#challenge-result").textContent = `Challenge ${challenge.id} is ${challenge.status}.`;
});

async function loadQueue() {
  const challenges = await api("/challenges?status=open");
  const queue = $("#queue");
  queue.replaceChildren(...challenges.map((challenge) => {
    const item = el("li");
    const note = el("input");
    note.placeholder = "Decision note";
    note.setAttribute("aria-label", "Decision note");
    item.append(
      el("div", `${challenge.raisedBy}: ${challenge.reason}`),
      el("div", `Receipt ${challenge.receiptId}`, "meta"),
      note,
    );
    for (const [decision, label] of [["upheld", "Uphold"], ["dismissed", "Dismiss"]]) {
      const button = el("button", label);
      button.type = "button";
      button.addEventListener("click", () => guarded(button, async () => {
        await api(`/challenges/${challenge.id}/decision`, {
          method: "POST", body: { decision, note: note.value || "No note" },
        });
        await loadQueue();
      }));
      item.append(button);
    }
    return item;
  }));
  if (!challenges.length) queue.append(el("li", "Nothing waiting."));
}

on("#refresh-queue", "click", loadQueue);

render().catch(showError);
