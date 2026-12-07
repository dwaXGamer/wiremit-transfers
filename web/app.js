// Web page for the transfers API. Plain JavaScript, no framework or build step.
//
// Two rules this file follows:
// 1. It never does money maths. Fees and totals always come from the API
//    (GET /quote while typing, POST /transfers to send), so the fee rule
//    lives in exactly one place: app/fees.py.
// 2. Text from the API is shown with textContent, never innerHTML, so a name
//    like "<script>" is displayed as text and can never run as code.

const $ = (selector) => document.querySelector(selector);

const STATUSES = ["PENDING", "PAID", "FAILED", "CANCELLED"];

const state = {
  customerId: null,
  recipients: new Map(), // id -> name, for the current customer
  filter: "", // "" means all statuses
  newTransferId: null, // highlighted after sending
};

const dateFormat = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Africa/Harare",
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});

// ------------------------------------------------------------------ helpers

// Calls the API and always returns { ok, status, body }, even when the network fails.
async function api(path, options = {}) {
  try {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const body = await response.json().catch(() => null);
    return { ok: response.ok, status: response.status, body };
  } catch (error) {
    if (error.name === "AbortError") throw error;
    return { ok: false, status: 0, body: { error: "Could not reach the API" } };
  }
}

// Creates an element: el("td", { text: "hi", className: "money" }, [children])
function el(tag, { text, className, ...attrs } = {}, children = []) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

// Formats an exact money string from the API ("1030.00") as "$1,030.00".
// It only adds commas to the text; it never turns money into a JavaScript number.
function money(value) {
  const [whole, cents = "00"] = String(value).split(".");
  return `$${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${cents}`;
}

function initials(name) {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((part) => part[0].toUpperCase()).join("");
}

function showNotice(box, kind, title, details = []) {
  box.className = `notice ${kind}`;
  box.replaceChildren(el("strong", { text: title }));
  if (details.length) {
    box.append(el("ul", {}, details.map((d) => el("li", { text: `${d.field}: ${d.message}` }))));
  }
}

function showError(box, result) {
  const body = result.body || {};
  showNotice(box, "error", `${body.error || "Something went wrong"} (${result.status || "network"})`, body.details || []);
}

// ------------------------------------------------------------------ health

async function checkHealth() {
  const badge = $("#health");
  const result = await api("/health");
  badge.className = `health ${result.ok ? "up" : "down"}`;
  badge.querySelector(".label").textContent = result.ok ? "API online" : "API or database offline";
}

// ------------------------------------------------------------------ customers and recipients

async function loadCustomers() {
  const result = await api("/customers");
  if (!result.ok) return showError($("#list-message"), result);
  $("#customer").replaceChildren(
    ...result.body.map((c) => el("option", { text: c.fullName, value: c.id })),
  );
  await customerChanged();
}

async function customerChanged() {
  state.customerId = $("#customer").value;
  state.filter = "";
  state.newTransferId = null;
  $("#result").replaceChildren();
  await loadRecipients();
  await loadTransfers();
}

async function loadRecipients() {
  const result = await api(`/customers/${state.customerId}/recipients`);
  const list = $("#recipient-list");
  state.recipients.clear();
  if (!result.ok) return showError($("#result"), result);

  const chips = result.body.map((r, index) => {
    state.recipients.set(r.id, r.fullName);
    const id = `recipient-${r.id}`;
    const input = el("input", { type: "radio", name: "recipient", value: r.id, id });
    if (index === 0) input.checked = true;
    return el("div", { className: "chip" }, [
      input,
      el("label", { for: id }, [el("span", { className: "avatar", text: initials(r.fullName) }), r.fullName]),
    ]);
  });
  list.replaceChildren(...(chips.length ? chips : [el("p", { className: "none", text: "No saved recipients yet." })]));
  updateReceivesLabel();
}

function selectedRecipientId() {
  const checked = document.querySelector('input[name="recipient"]:checked');
  return checked ? Number(checked.value) : 0;
}

function updateReceivesLabel() {
  const name = state.recipients.get(selectedRecipientId());
  $("#receives-label").textContent = name ? `${name.split(" ")[0]} receives` : "They receive";
}

// ------------------------------------------------------------------ live quote

let quoteTimer;
let quoteRequest;

function amountValue() {
  return $("#amount").value.trim().replaceAll(",", "").replace(/^\$/, "");
}

function setQuote(quote) {
  $("#q-amount").textContent = quote ? money(quote.amount) : "-";
  $("#q-fee").textContent = quote ? money(quote.fee) : "-";
  $("#q-total").textContent = quote ? money(quote.total) : "-";
}

function setQuoteNote(text, isError = false) {
  const note = $("#quote-note");
  note.textContent = text;
  note.classList.toggle("error", isError);
  $(".amount-box").classList.toggle("invalid", isError);
}

// Waits until typing pauses for 250 ms, then asks the API for the fee.
function amountChanged() {
  clearTimeout(quoteTimer);
  quoteTimer = setTimeout(fetchQuote, 250);
}

async function fetchQuote() {
  const amount = amountValue();
  quoteRequest?.abort(); // a newer keystroke wins over an older request
  if (!amount) {
    setQuote(null);
    return setQuoteNote("Enter an amount between $10.00 and $1,000.00.");
  }

  quoteRequest = new AbortController();
  let result;
  try {
    result = await api(`/quote?amount=${encodeURIComponent(amount)}`, { signal: quoteRequest.signal });
  } catch {
    return; // aborted by a newer request
  }

  if (result.ok) {
    setQuote(result.body);
    setQuoteNote("Fee and total calculated by the server, to the cent.");
  } else {
    setQuote(null);
    const detail = result.body?.details?.[0]?.message ?? result.body?.error ?? "Invalid amount";
    setQuoteNote(detail, true);
  }
}

// ------------------------------------------------------------------ send

async function createTransfer(event) {
  event.preventDefault(); // we send JSON ourselves instead of a normal form post
  const box = $("#result");
  const button = $("#send");
  button.disabled = true;

  const result = await api("/transfers", {
    method: "POST",
    body: JSON.stringify({
      customerId: Number(state.customerId),
      recipientId: selectedRecipientId(),
      amount: amountValue(), // sent as a string so it stays exact; the server validates it
    }),
  });
  button.disabled = false;

  if (!result.ok) return showError(box, result);

  const t = result.body;
  const name = state.recipients.get(t.recipientId) ?? "your recipient";
  showNotice(box, "ok", `Transfer #${t.id} sent: ${name} receives ${money(t.amount)}. You pay ${money(t.total)} including a ${money(t.fee)} fee.`);
  state.newTransferId = t.id;
  state.filter = "";
  $("#amount").value = "";
  setQuote(null);
  setQuoteNote("Enter an amount between $10.00 and $1,000.00.");
  await loadTransfers();
  loadReports();
}

// ------------------------------------------------------------------ transfers list

async function loadTransfers() {
  const base = `/customers/${state.customerId}/transfers`;
  // All transfers give the counts on the filter buttons; the list itself
  // uses the API's ?status= filter when one is chosen.
  const all = await api(base);
  const shown = state.filter ? await api(`${base}?status=${state.filter}`) : all;

  $("#list-message").replaceChildren();
  if (!all.ok || !shown.ok) {
    $("#transfers").replaceChildren();
    return showError($("#list-message"), all.ok ? shown : all);
  }

  renderFilters(all.body);
  $("#transfers").replaceChildren(...shown.body.map(transferRow));
  $("#empty").hidden = shown.body.length > 0;
  const name = $("#customer").selectedOptions[0]?.textContent ?? "";
  $("#list-sub").textContent = `${name}, newest first.`;
}

function renderFilters(transfers) {
  const counts = Object.fromEntries(STATUSES.map((s) => [s, 0]));
  for (const t of transfers) counts[t.status] += 1;

  const options = [["", "All", transfers.length], ...STATUSES.map((s) => [s, s[0] + s.slice(1).toLowerCase(), counts[s]])];
  $("#filters").replaceChildren(
    ...options.map(([value, label, count]) => {
      const button = el("button", { type: "button", className: "filter", "aria-pressed": String(state.filter === value) }, [
        label,
        el("span", { className: "count", text: String(count) }),
      ]);
      button.addEventListener("click", () => {
        state.filter = value;
        loadTransfers();
      });
      return button;
    }),
  );
}

function transferRow(t) {
  const name = state.recipients.get(t.recipientId) ?? `Recipient #${t.recipientId}`;
  const actions = el("div", { className: "actions" });
  if (t.status === "PENDING") actions.append(cancelButton(t.id, actions));

  return el("li", { className: `transfer${t.id === state.newTransferId ? " is-new" : ""}` }, [
    el("span", { className: "avatar lg", text: initials(name), "aria-hidden": "true" }),
    el("div", { className: "who" }, [
      el("strong", { text: name }),
      el("span", { text: `#${t.id} · ${dateFormat.format(new Date(t.createdAt))}` }),
    ]),
    el("div", { className: "money" }, [
      el("strong", { text: money(t.total) }),
      el("span", { text: `${money(t.amount)} + ${money(t.fee)} fee` }),
    ]),
    el("div", { className: "status" }, [el("span", { className: `badge ${t.status}`, text: t.status })]),
    actions,
  ]);
}

// Two-step cancel: the first click asks, the second click cancels.
// No pop-up dialog, and nothing happens by accident.
function cancelButton(id, actions) {
  const button = el("button", { type: "button", className: "btn-ghost", text: "Cancel" });
  button.addEventListener("click", () => {
    const confirm = el("button", { type: "button", className: "btn-danger", text: "Confirm cancel" });
    const keep = el("button", { type: "button", className: "btn-ghost", text: "Keep" });
    keep.addEventListener("click", () => actions.replaceChildren(cancelButton(id, actions)));
    confirm.addEventListener("click", () => cancelTransfer(id, confirm, keep));
    actions.replaceChildren(keep, confirm);
    confirm.focus();
  });
  return button;
}

async function cancelTransfer(id, ...buttons) {
  buttons.forEach((b) => (b.disabled = true));
  const result = await api(`/transfers/${id}/cancel`, { method: "PATCH" });
  await loadTransfers(); // reload first, so the list shows the real status
  loadReports();
  if (result.ok) {
    showNotice($("#list-message"), "ok", `Transfer #${id} cancelled.`);
  } else {
    showError($("#list-message"), result); // e.g. 409 if it was paid or cancelled meanwhile
  }
}

// ------------------------------------------------------------------ reports (queries.sql)

// Shows the three Task 1 queries. The API runs the exact SQL in queries.sql.
async function loadReports() {
  const result = await api("/reports");
  const box = $("#reports-message");
  box.replaceChildren();
  if (!result.ok) {
    ["#report-a", "#report-b", "#report-c"].forEach((id) => $(id).replaceChildren());
    return showError(box, result);
  }

  const { pendingOverOneHour, monthlyTotals, neverSent } = result.body;
  fillReport("#report-a", pendingOverOneHour, (r) =>
    reportRow(`${r.customer} to ${r.recipient}`, `#${r.id} · since ${dateFormat.format(new Date(r.createdAt))}`, money(r.total), `${money(r.amount)} + ${money(r.fee)} fee`),
  );
  fillReport("#report-b", monthlyTotals, (r) =>
    reportRow(r.fullName, `Customer #${r.id}`, money(r.totalAmount), `${money(r.totalFees)} in fees`),
  );
  fillReport("#report-c", neverSent, (r) => reportRow(r.fullName, `Customer #${r.id}`));
}

function fillReport(selector, rows, toRow) {
  const items = rows.length ? rows.map(toRow) : [el("li", { className: "report-empty", text: "None right now." })];
  $(selector).replaceChildren(...items);
}

function reportRow(title, subtitle, amount, amountNote) {
  const children = [el("div", { className: "who" }, [el("strong", { text: title }), el("span", { text: subtitle })])];
  if (amount) {
    children.push(el("div", { className: "money" }, [el("strong", { text: amount }), el("span", { text: amountNote })]));
  }
  return el("li", { className: "report-row" }, children);
}

// ------------------------------------------------------------------ start

$("#customer").addEventListener("change", customerChanged);
$("#recipient-list").addEventListener("change", updateReceivesLabel);
$("#amount").addEventListener("input", amountChanged);
$("#new-transfer").addEventListener("submit", createTransfer);
$("#refresh-reports").addEventListener("click", loadReports);

checkHealth();
setInterval(checkHealth, 30000);
loadCustomers();
loadReports();
