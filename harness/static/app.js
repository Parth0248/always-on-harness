"use strict";

const byId = id => document.getElementById(id);
const views = ["overview", "inbox", "timers", "memory", "approvals", "outbox"];
const storageKey = "relay-session-token";
let token = sessionStorage.getItem(storageKey) || "";
let previous = "";
let refreshNumber = 0;
let appliedRefresh = 0;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function button(text, action, primary = false) {
  const element = node("button", text, primary ? "button primary" : "button quiet");
  element.type = "button";
  element.addEventListener("click", () => runAction(element, action));
  return element;
}

function status(online, text) {
  const element = byId("connection");
  element.replaceChildren(node("i"), document.createTextNode(text));
  element.classList.toggle("online", online);
}

function notice(message = "", error = false) {
  const element = byId("notice");
  element.textContent = message;
  element.classList.toggle("error", error);
  element.hidden = !message;
}

function lock() {
  token = "";
  previous = "";
  sessionStorage.removeItem(storageKey);
  byId("console").hidden = true;
  byId("signin").hidden = false;
  byId("lock").hidden = true;
  ["message-form", "timer-form", "memory-form"].forEach(id => byId(id).reset());
  document.querySelectorAll(".entries").forEach(element => element.replaceChildren());
  setView("overview");
  status(false, "Disconnected");
  byId("token").focus();
}

async function request(path, data) {
  const credential = token;
  const headers = { Authorization: "Bearer " + credential };
  const options = { headers };
  if (data !== undefined) {
    headers["Content-Type"] = "application/json";
    options.method = "POST";
    options.body = JSON.stringify(data);
  }
  const response = await fetch(path, options);
  if (response.status === 401 && credential === token) lock();
  if (!response.ok) {
    const result = await response.json().catch(() => ({}));
    throw new Error(result.error || "The server could not complete the request.");
  }
  return response;
}

async function refresh() {
  if (!token) return;
  const number = ++refreshNumber;
  const credential = token;
  const response = await request("/api/state");
  const serialized = await response.text();
  if (credential !== token || number < appliedRefresh) return;
  appliedRefresh = number;
  if (serialized !== previous) {
    render(JSON.parse(serialized));
    previous = serialized;
  }
  status(true, "Connected");
  byId("signin").hidden = true;
  byId("console").hidden = false;
  byId("lock").hidden = false;
}

function setView(view) {
  if (!views.includes(view)) return;
  for (const name of views) {
    byId("view-" + name).hidden = name !== view;
  }
  for (const tab of byId("tabs").querySelectorAll("button")) {
    if (tab.dataset.tab === view) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  notice();
}

function date(timestamp) {
  return new Date(timestamp * 1000).toLocaleString(undefined, {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
}

function title(text) {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function summary(text) {
  return text.length > 95 ? text.slice(0, 94) + "…" : text;
}

function card(label, state, body, meta) {
  const card = node("article", undefined, "entry");
  const heading = node("div", undefined, "entry-top");
  heading.append(node("h3", label));
  if (state) heading.append(node("span", title(state), "tag " + state));
  card.append(heading);
  if (body) card.append(node("p", body));
  if (meta) card.append(node("div", meta, "meta"));
  return card;
}

function putList(id, items, make, empty) {
  const area = byId(id);
  const stamp = JSON.stringify(items);
  if (area.dataset.stamp === stamp && area.childElementCount) return;
  area.dataset.stamp = stamp;
  area.replaceChildren(...(items.length ? items.map(make) : [node("p", empty, "empty")]));
}

function inbox(item) {
  return card("Event " + item.id + " · " + title(item.source), item.status, item.prompt,
    date(item.created_at) + " · " + item.attempts + (item.attempts === 1 ? " attempt" : " attempts") +
    (item.runner ? " · " + item.runner : ""));
}

function outbox(item) {
  const label = title(item.kind) + " · Event " + item.event_id;
  const entry = card(label, item.decision || item.source, item.text, date(item.created_at));
  if (item.decision === "approved" && item.kind === "receipt") {
    entry.append(actions(button("Download " + item.filename, () => download(item.approval_id, item.filename))));
  }
  return entry;
}

function timer(item, compact = false) {
  const cadence = item.interval_seconds ? "Every " + item.interval_seconds + "s" : "One-time";
  const entry = card(item.label, item.active ? "active" : "inactive", compact ? null : item.prompt,
    (item.active ? date(item.next_at) + " · " : "") + cadence);
  if (item.active && !compact) {
    entry.append(actions(button("Cancel timer", () => mutate("/api/timers/" + item.id + "/cancel", {}, "Timer cancelled."))));
  }
  return entry;
}

function actions(...buttons) {
  const area = node("div", undefined, "actions");
  area.append(...buttons);
  return area;
}

function approval(item, compact = false) {
  const entry = card(item.filename, item.status, null, "Event " + item.event_id + " · " + date(item.created_at));
  if (compact) return entry;
  entry.append(node("pre", item.content));
  if (item.status === "pending") {
    const path = "/api/approvals/" + item.id + "/decision";
    entry.append(actions(
      button("Approve export", () => mutate(path, { decision: "approved" }, "Export approved and ready to download."), true),
      button("Deny export", () => mutate(path, { decision: "denied" }, "Export denied.")),
    ));
  }
  if (item.status === "approved") {
    entry.append(actions(button("Download " + item.filename, () => download(item.id, item.filename))));
  }
  return entry;
}

function memory(item, compact = false) {
  const entry = card(item.key, null, compact ? summary(item.value) : item.value);
  if (!compact) {
    entry.append(actions(
      button("Edit", () => {
        const form = byId("memory-form");
        form.elements.key.value = item.key;
        form.elements.value.value = item.value;
        form.elements.value.focus();
      }),
      button("Delete", () => mutate("/api/memory/delete", { key: item.key }, "Note deleted.")),
    ));
  }
  return entry;
}

function render(state) {
  const active = state.timers.filter(item => item.active).sort((a, b) => a.next_at - b.next_at);
  const pending = state.approvals.filter(item => item.status === "pending");
  byId("mode").textContent = state.runner + " runner";
  byId("nav-inbox").textContent = state.counts.inbox || "";
  byId("nav-timers").textContent = active.length || "";
  byId("nav-approvals").textContent = state.counts.approvals || "";
  putList("inbox-list", state.inbox, inbox, "Requests and timer events will appear here.");
  putList("recent-outbox", state.outbox.slice(0, 3), outbox, "Replies and decisions will appear here.");
  putList("outbox-list", state.outbox, outbox, "The outbox is empty.");
  putList("recent-timers", active.slice(0, 2), item => timer(item, true), "No upcoming timers.");
  putList("timer-list", [...active, ...state.timers.filter(item => !item.active)], item => timer(item), "No timers have been created.");
  putList("recent-approvals", pending.slice(0, 2), item => approval(item, true), "No exports are waiting for approval.");
  putList("approval-list", state.approvals, item => approval(item), "Drafts appear here when a runner proposes an export.");
  putList("recent-memory", state.memory.slice(0, 2), item => memory(item, true), "No notes saved yet.");
  putList("memory-list", state.memory, item => memory(item), "Add a note to give Relay context on later runs.");
}

async function runAction(element, action) {
  element.disabled = true;
  try {
    await action();
  } catch (error) {
    notice(error.message, true);
  } finally {
    element.disabled = false;
  }
}

async function mutate(path, data, message) {
  const response = await request(path, data);
  const result = await response.json();
  notice(typeof message === "function" ? message(result) : message);
  // A committed mutation remains successful if the following refresh loses its connection.
  await poll();
}

async function download(id, filename) {
  const response = await request("/api/artifacts/" + id);
  const url = URL.createObjectURL(await response.blob());
  const link = node("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function bindForm(id, path, normalize, success) {
  byId(id).addEventListener("submit", event => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = normalize(Object.fromEntries(new FormData(form)));
    runAction(form.querySelector('button[type="submit"]'), async () => {
      await mutate(path, data, success);
      form.reset();
    });
  });
}

bindForm("message-form", "/api/inbox", data => data, result => "Request queued as event " + result.id + ".");
bindForm("memory-form", "/api/memory", data => data, "Note saved.");
bindForm("timer-form", "/api/timers", data => ({
  ...data, delay: Number(data.delay), interval: data.interval ? Number(data.interval) : null,
}), "Timer scheduled.");

byId("auth-form").addEventListener("submit", async event => {
  event.preventDefault();
  const error = byId("auth-error");
  const field = byId("token");
  error.textContent = "";
  token = field.value.trim();
  if (!token) {
    error.textContent = "Enter an access token.";
    return;
  }
  try {
    await refresh();
    if (token) sessionStorage.setItem(storageKey, token);
    field.value = "";
  } catch (failure) {
    error.textContent = failure.message;
  }
});

async function poll() {
  try {
    await refresh();
  } catch {
    if (token) status(false, "Reconnecting");
  }
}

document.addEventListener("click", event => {
  const button = event.target.closest("[data-tab]");
  if (button) setView(button.dataset.tab);
});
byId("lock").addEventListener("click", lock);
byId("refresh").addEventListener("click", poll);
setInterval(poll, 1000);
poll();
