const authCard = document.querySelector("#auth-card");
const authTitle = document.querySelector("#auth-title");
const authIntro = document.querySelector("#auth-intro");
const setupForm = document.querySelector("#setup-form");
const loginForm = document.querySelector("#login-form");
const authMessage = document.querySelector("#auth-message");
const dashboard = document.querySelector("#dashboard");
const adminMessage = document.querySelector("#admin-message");

async function request(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed.");
  return result;
}

function showAuthMessage(message) {
  authMessage.textContent = message;
  authMessage.hidden = false;
}

function showAdminMessage(message, error = false) {
  adminMessage.textContent = message;
  adminMessage.classList.toggle("is-error", error);
  adminMessage.hidden = false;
}

async function showDashboard() {
  authCard.hidden = true;
  dashboard.hidden = false;
  await refreshData();
}

async function initialize() {
  try {
    const status = await request("/api/status");
    if (status.authenticated) {
      await showDashboard();
    } else if (status.setupRequired) {
      authTitle.textContent = "Create your admin password";
      authIntro.textContent = "Set a password to protect the dashboard. It must be at least 12 characters.";
      setupForm.hidden = false;
    } else {
      authTitle.textContent = "Welcome back";
      authIntro.textContent = "Sign in to view website activity.";
      loginForm.hidden = false;
    }
  } catch (_) {
    authTitle.textContent = "Start the website server";
    authIntro.textContent = "The admin panel needs the Veridium site server. Start it with run_site.bat, then refresh this page.";
  }
}

setupForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(setupForm);
  const password = data.get("password");
  if (password !== data.get("confirm")) {
    showAuthMessage("Those passwords do not match.");
    return;
  }
  try {
    await request("/api/setup", { method: "POST", body: JSON.stringify({ password }) });
    await showDashboard();
  } catch (error) {
    showAuthMessage(error.message);
  }
});

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const password = new FormData(loginForm).get("password");
  try {
    await request("/api/login", { method: "POST", body: JSON.stringify({ password }) });
    await showDashboard();
  } catch (error) {
    showAuthMessage(error.message);
  }
});

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "—" : date.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata", day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

function textCell(row, text, tag = "td", className = "") {
  const cell = document.createElement(tag);
  if (className) cell.className = className;
  cell.textContent = text ?? "";
  row.append(cell);
  return cell;
}

function renderInquiries(items) {
  const table = document.querySelector("#inquiries-table");
  table.replaceChildren();
  document.querySelector("#inquiry-count").textContent = items.length;
  if (!items.length) {
    const row = document.createElement("tr");
    const empty = textCell(row, "No enquiries match these filters.", "td", "empty-row");
    empty.colSpan = 5;
    table.append(row);
    return;
  }
  for (const item of items) {
    const row = document.createElement("tr");
    const contact = document.createElement("td");
    const name = document.createElement("strong");
    name.textContent = item.name;
    const email = document.createElement("a");
    email.href = `mailto:${item.email}`;
    email.textContent = item.email;
    contact.append(name, email);
    row.append(contact);

    const company = document.createElement("td");
    const companyName = document.createElement("strong");
    companyName.textContent = item.company;
    const interest = document.createElement("span");
    interest.className = "table-secondary";
    interest.textContent = item.interest;
    company.append(companyName, interest);
    if (item.message) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.className = "details-button";
      summary.textContent = "View message";
      const message = document.createElement("p");
      message.className = "details-message";
      message.textContent = item.message;
      details.append(summary, message);
      company.append(details);
    }
    row.append(company);

    textCell(row, formatDate(item.created_at));
    const statusCell = document.createElement("td");
    const select = document.createElement("select");
    select.className = "status-select";
    select.setAttribute("aria-label", `Enquiry status for ${item.name}`);
    for (const [value, label] of [["new", "New"], ["contacted", "Contacted"], ["closed", "Closed"]]) {
      const option = new Option(label, value, false, item.status === value);
      select.append(option);
    }
    select.addEventListener("change", () => updateStatus("/api/admin/inquiry-status", item.id, select.value));
    statusCell.append(select);
    row.append(statusCell);
    const action = document.createElement("td");
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "action-button";
    remove.textContent = "Delete";
    remove.addEventListener("click", async () => {
      if (!window.confirm(`Delete the enquiry from ${item.name}? This cannot be undone.`)) return;
      await mutate("/api/admin/delete-inquiry", { id: item.id });
    });
    action.append(remove);
    row.append(action);
    table.append(row);
  }
}

function renderReviews(items) {
  const list = document.querySelector("#reviews-admin-list");
  list.replaceChildren();
  document.querySelector("#review-count").textContent = items.length;
  if (!items.length) {
    const empty = document.createElement("p");
    empty.className = "empty-row";
    empty.textContent = "No reviews match these filters.";
    list.append(empty);
    return;
  }
  for (const item of items) {
    const card = document.createElement("article");
    card.className = "admin-review";
    const top = document.createElement("div");
    top.className = "admin-review-top";
    const name = document.createElement("strong");
    name.textContent = item.name;
    const status = document.createElement("span");
    status.className = `review-status status-${item.status}`;
    status.textContent = item.status;
    top.append(name, status);
    const meta = document.createElement("div");
    meta.className = "admin-review-meta";
    meta.textContent = `${item.company || "No company supplied"} · ${formatDate(item.created_at)}`;
    const stars = document.createElement("div");
    stars.className = "admin-review-stars";
    stars.setAttribute("aria-label", `${item.rating} out of 5 stars`);
    stars.textContent = "★".repeat(item.rating) + "☆".repeat(5 - item.rating);
    const body = document.createElement("p");
    body.className = "admin-review-body";
    body.textContent = item.body;
    const actions = document.createElement("div");
    actions.className = "admin-review-actions";
    for (const [label, state] of [["Approve", "approved"], ["Reject", "rejected"]]) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.action = state === "approved" ? "approve" : "reject";
      button.textContent = label;
      button.disabled = item.status === state;
      button.addEventListener("click", () => mutate("/api/admin/review-status", { id: item.id, status: state }));
      actions.append(button);
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "action-button";
    remove.textContent = "Delete";
    remove.addEventListener("click", async () => {
      if (!window.confirm("Delete this review permanently? This cannot be undone.")) return;
      await mutate("/api/admin/delete-review", { id: item.id });
    });
    actions.append(remove);
    card.append(top, meta, stars, body, actions);
    list.append(card);
  }
}

function renderTrend(items) {
  const chart = document.querySelector("#traffic-chart");
  chart.replaceChildren();
  const days = [];
  const byDay = new Map(items.map((item) => [item.day, item.visitors]));
  const today = new Date();
  for (let i = 13; i >= 0; i -= 1) {
    const date = new Date(today);
    date.setDate(today.getDate() - i);
    const key = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(date);
    days.push({ key, visitors: byDay.get(key) || 0 });
  }
  const max = Math.max(1, ...days.map((day) => day.visitors));
  for (const day of days) {
    const column = document.createElement("div");
    column.className = "chart-day";
    const count = document.createElement("small");
    count.textContent = day.visitors;
    const bar = document.createElement("span");
    bar.className = "chart-bar";
    bar.style.height = `${Math.max(3, (day.visitors / max) * 92)}px`;
    const label = document.createElement("small");
    label.textContent = new Date(`${day.key}T12:00:00+05:30`).toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short" });
    column.title = `${day.key}: ${day.visitors} unique sessions`;
    column.append(count, bar, label);
    chart.append(column);
  }
}

async function refreshData() {
  const query = new URLSearchParams();
  const values = {
    q: document.querySelector("#filter-search").value.trim(),
    from: document.querySelector("#filter-from").value,
    to: document.querySelector("#filter-to").value,
    inquiry_status: document.querySelector("#filter-inquiry-status").value,
    review_status: document.querySelector("#filter-review-status").value,
  };
  Object.entries(values).forEach(([key, value]) => { if (value) query.set(key, value); });
  try {
    const data = await request(`/api/admin/data?${query.toString()}`);
    document.querySelector("#stat-visitors").textContent = data.stats.visitorsToday;
    document.querySelector("#stat-pageviews").textContent = data.stats.pageviewsToday;
    document.querySelector("#stat-inquiries").textContent = data.stats.totalInquiries;
    document.querySelector("#stat-pending").textContent = data.stats.pendingReviews;
    renderTrend(data.trend);
    renderInquiries(data.inquiries);
    renderReviews(data.reviews);
    adminMessage.hidden = true;
  } catch (error) {
    showAdminMessage(error.message, true);
    if (/sign in/i.test(error.message)) {
      dashboard.hidden = true;
      authCard.hidden = false;
      loginForm.hidden = false;
      showAuthMessage("Your session expired. Sign in again.");
    }
  }
}

async function mutate(url, data) {
  try {
    await request(url, { method: "POST", body: JSON.stringify(data) });
    await refreshData();
    showAdminMessage("Changes saved.");
  } catch (error) {
    showAdminMessage(error.message, true);
  }
}

document.querySelector("#apply-filters").addEventListener("click", refreshData);
document.querySelector("#refresh-button").addEventListener("click", refreshData);
document.querySelector("#filter-search").addEventListener("keydown", (event) => {
  if (event.key === "Enter") refreshData();
});
document.querySelector("#logout-button").addEventListener("click", async () => {
  try { await request("/api/logout", { method: "POST", body: "{}" }); } catch (_) { /* show sign-in either way */ }
  dashboard.hidden = true;
  authCard.hidden = false;
  loginForm.hidden = false;
  setupForm.hidden = true;
  authTitle.textContent = "Signed out";
  authIntro.textContent = "Sign in to view website activity.";
  authMessage.hidden = true;
});

initialize();
window.setInterval(() => {
  if (!dashboard.hidden) refreshData();
}, 30_000);
