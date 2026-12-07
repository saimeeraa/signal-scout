const HISTORY_KEY = "signal-scout-history-v1";
const state = { rows: [], errors: [], busy: false, jobId: null, logs: [], history: [], selectedHistoryId: null, currentView: "scan-view" };
const $ = (selector) => document.querySelector(selector);

const domainsInput = $("#domains");
const resultsBody = $("#results-body");
const filterInput = $("#filter");
const scanButton = $("#scan-button");
const downloadMenu = $("#download-options");
const activityLog = $("#activity-log");
const activityState = $("#activity-state");
const activitySummary = $("#activity-summary");
const activityLive = $("#activity-live");
const stopButton = $("#stop-button");
const historyList = $("#history-list");
const historyDetail = $("#history-detail");
const historyResultsBody = $("#history-results-body");
const historyDownloadMenu = $("#history-download-options");

function domainCount(raw) {
  return [...new Set(raw.split(/[\s,;]+/).map((value) => value.trim().replace(/^https?:\/\//i, "").split(/[/?#]/)[0].replace(/^www\./i, "").toLowerCase()).filter(Boolean))].length;
}

function updateDomainCount() {
  const count = domainCount(domainsInput.value);
  $("#domain-count").textContent = `${count} domain${count === 1 ? "" : "s"} detected`;
}

function resetActivity() {
  state.logs = [];
  activityLog.innerHTML = `<div class="activity-empty" id="activity-empty"><span class="activity-empty-icon">◌</span><strong>Starting scan</strong><small>Waiting for the first domain update.</small></div>`;
  activityState.textContent = "Queued";
  activityState.className = "activity-state";
  activityLive.hidden = true;
  activitySummary.textContent = "0 events";
}

function renderActivity(logs, status) {
  if (!logs.length) return;
  state.logs = logs;
  activityLog.innerHTML = logs.map((entry) => {
    const kind = entry.status || "started";
    const icon = { started: "→", scanning: "…", found: "✓", empty: "–", error: "!" }[kind] || "•";
    const domain = entry.domain ? `<span class="activity-domain">${escapeHTML(entry.domain)}</span>` : "";
    const time = entry.time ? `<span class="activity-time">${escapeHTML(entry.time)}</span>` : "";
    return `<div class="activity-entry ${escapeHTML(kind)}"><span class="activity-dot">${icon}</span><div><span class="activity-message">${time}${escapeHTML(entry.message || "Update")}</span>${domain}</div></div>`;
  }).join("");
  activityLog.scrollTop = activityLog.scrollHeight;
  const label = status === "running" ? "Scanning" : status === "done" ? "Complete" : status === "failed" ? "Failed" : status === "cancelled" ? "Stopped" : "Queued";
  activityState.textContent = label;
  activityState.className = `activity-state ${status}`;
  activityLive.hidden = status !== "running";
  activitySummary.textContent = `${logs.length} event${logs.length === 1 ? "" : "s"}`;
}

function escapeHTML(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;" }[char]));
}

function visibleRows() {
  const term = filterInput.value.trim().toLowerCase();
  if (!term) return state.rows;
  return state.rows.filter((row) => `${row.email} ${row.domain} ${row.source_url}`.toLowerCase().includes(term));
}

function renderRows() {
  const rows = visibleRows();
  if (!rows.length) {
    resultsBody.innerHTML = `<tr class="empty-row"><td colspan="4"><div class="empty-state"><div class="empty-icon">${state.rows.length ? "⌕" : "◎"}</div><strong>${state.rows.length ? "No matching results" : "Your results will appear here"}</strong><span>${state.rows.length ? "Try a different filter." : "Start with a list of domains above."}</span></div></td></tr>`;
    return;
  }
  resultsBody.innerHTML = rows.map((row) => `<tr><td>${escapeHTML(row.email)}</td><td>${escapeHTML(row.domain)}</td><td><a href="${escapeHTML(row.source_url)}" target="_blank" rel="noreferrer">${escapeHTML(row.source_url)}</a></td><td><span class="type-pill">${escapeHTML(row.kind || "public page")}</span></td></tr>`).join("");
}

function updateStats() {
  const uniqueEmails = new Set(state.rows.map((row) => row.email));
  const uniqueDomains = new Set(state.rows.map((row) => row.domain));
  const uniqueSources = new Set(state.rows.map((row) => row.source_url));
  $("#stat-emails").textContent = uniqueEmails.size;
  $("#stat-domains").textContent = uniqueDomains.size;
  $("#stat-sources").textContent = uniqueSources.size;
  const completedDomains = new Set(state.logs.filter((entry) => ["found", "empty", "error"].includes(entry.status) && entry.domain).map((entry) => entry.domain));
  const hasRows = state.rows.length > 0;
  $("#copy-emails").disabled = !hasRows;
  $("#copy-csv").disabled = !hasRows;
  $("#download-menu").disabled = !hasRows;
  $("#stat-domains").textContent = completedDomains.size || new Set(state.rows.map((row) => row.domain)).size;
  $("#stat-issues").textContent = new Set(state.errors.map((entry) => entry.domain)).size;
}

function csvValue(value) {
  const text = String(value ?? "");
  return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

function asCSV(rows) {
  return ["email,domain,source_url,type", ...rows.map((row) => [row.email, row.domain, row.source_url, row.kind || "public page"].map(csvValue).join(","))].join("\n");
}

function asMarkdown(rows) {
  return ["| Email | Domain | Source page | Type |", "| --- | --- | --- | --- |", ...rows.map((row) => `| ${row.email.replaceAll("|", "\\|")} | ${row.domain} | ${row.source_url.replaceAll("|", "\\|")} | ${row.kind || "public page"} |`)].join("\n");
}

async function copyText(text, button) {
  try {
    await navigator.clipboard.writeText(text);
    const original = button.textContent;
    button.textContent = "Copied ✓";
    setTimeout(() => { button.textContent = original; }, 1300);
  } catch {
    window.prompt("Copy this text:", text);
  }
}

function download(text, filename, type) {
  const blob = new Blob([text], { type });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

function loadHistory() {
  try {
    const saved = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
    state.history = Array.isArray(saved) ? saved : [];
  } catch {
    state.history = [];
  }
}

function persistHistory() {
  state.history = state.history.slice(0, 50);
  localStorage.setItem(HISTORY_KEY, JSON.stringify(state.history));
  $("#history-count").textContent = state.history.length;
}

function formatDate(value) {
  try {
    return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
  } catch {
    return value;
  }
}

function saveCurrentScan(result, status) {
  const record = {
    id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
    createdAt: new Date().toISOString(),
    status,
    domains: result.scanned_domains || [],
    invalidDomains: result.invalid_domains || [],
    rows: state.rows,
    errors: state.errors,
  };
  state.history.unshift(record);
  persistHistory();
  renderHistory();
}

function renderHistory() {
  $("#history-count").textContent = state.history.length;
  $("#export-history").disabled = state.history.length === 0;
  $("#clear-history").disabled = state.history.length === 0;
  if (!state.history.length) {
    historyList.innerHTML = `<div class="history-empty"><strong>No saved scans yet</strong><span>Complete a scan and it will appear here automatically.</span></div>`;
    return;
  }
  historyList.innerHTML = `<div class="history-row header"><div>SCAN</div><div>EMAILS</div><div>DOMAINS</div><div>ISSUES</div><div></div></div>${state.history.map((record) => {
    const emailCount = new Set((record.rows || []).map((row) => row.email)).size;
    const issueCount = (record.errors || []).length;
    return `<div class="history-row"><div><strong>${escapeHTML(formatDate(record.createdAt))}</strong><small>${escapeHTML(record.status || "done")} · ${record.rows?.length || 0} saved rows</small></div><div class="history-number">${emailCount}</div><div class="history-number">${(record.domains || []).length}</div><div class="history-number">${issueCount}</div><div><button class="history-open" data-open-history="${escapeHTML(record.id)}" type="button">Open</button></div></div>`;
  }).join("")}`;
}

function openHistory(id) {
  const record = state.history.find((item) => item.id === id);
  if (!record) return;
  state.selectedHistoryId = id;
  const rows = record.rows || [];
  $("#history-detail-title").textContent = `${formatDate(record.createdAt)} · ${new Set(rows.map((row) => row.email)).size} emails`;
  historyResultsBody.innerHTML = rows.length ? rows.map((row) => `<tr><td>${escapeHTML(row.email)}</td><td>${escapeHTML(row.domain)}</td><td><a href="${escapeHTML(row.source_url)}" target="_blank" rel="noreferrer">${escapeHTML(row.source_url)}</a></td><td><span class="type-pill">${escapeHTML(row.kind || "public page")}</span></td></tr>`).join("") : `<tr class="empty-row"><td colspan="4"><div class="empty-state"><div class="empty-icon">◎</div><strong>No emails were found</strong><span>This scan is still saved with its error details.</span></div></td></tr>`;
  historyDetail.hidden = false;
}

function selectedHistoryRows() {
  return state.history.find((item) => item.id === state.selectedHistoryId)?.rows || [];
}

function switchView(viewId) {
  state.currentView = viewId;
  document.querySelectorAll(".view-panel").forEach((panel) => { panel.hidden = panel.id !== viewId; });
  document.querySelectorAll(".view-tab").forEach((button) => {
    const active = button.dataset.view === viewId;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
  });
  if (viewId === "history-view") renderHistory();
}

async function pollScanJob() {
  const response = await fetch(`/api/scan/status?job_id=${encodeURIComponent(state.jobId)}`);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Could not read scan activity");
  renderActivity(data.logs || [], data.status);
  if (["done", "failed", "cancelled"].includes(data.status)) return { ...(data.result || { results: [], errors: [] }), jobStatus: data.status };
  await new Promise((resolve) => setTimeout(resolve, 300));
  return pollScanJob();
}

async function scan() {
  if (state.busy) return;
  state.busy = true;
  scanButton.disabled = true;
  stopButton.hidden = false;
  stopButton.disabled = false;
  stopButton.textContent = "Stop scan";
  scanButton.querySelector("span").textContent = "Scanning…";
  $("#results-title").textContent = "Scanning public pages…";
  $("#error-box").hidden = true;
  state.rows = [];
  state.errors = [];
  resetActivity();
  updateStats();
  try {
    const response = await fetch("/api/scan/start", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ domains: domainsInput.value, max_pages: Number($("#max-pages").value) }) });
    const start = await response.json();
    if (!response.ok) throw new Error(start.error || "Scan failed");
    state.jobId = start.job_id;
    const data = await pollScanJob();
    state.rows = data.results || [];
    state.errors = data.errors || [];
    const stopped = data.jobStatus === "cancelled";
    $("#results-title").textContent = stopped ? `Scan stopped — ${state.rows.length} email${state.rows.length === 1 ? "" : "s"} saved` : state.rows.length ? `${state.rows.length} public email${state.rows.length === 1 ? "" : "s"} found` : "Scan complete — no public emails found";
    if (state.errors.length) {
      $("#error-box").hidden = false;
      $("#error-box").textContent = state.errors.map((entry) => `${entry.domain}: ${entry.message}`).join("\n");
    }
    saveCurrentScan(data, data.jobStatus || "done");
  } catch (error) {
    state.rows = [];
    $("#results-title").textContent = "Couldn’t complete the scan";
    $("#error-box").hidden = false;
    $("#error-box").textContent = error.message || "The local server may not be running.";
  } finally {
    state.busy = false;
    scanButton.disabled = false;
    stopButton.hidden = true;
    scanButton.querySelector("span").textContent = "Scan public pages";
    updateStats();
    renderRows();
  }
}

async function stopScan() {
  if (!state.busy || !state.jobId) return;
  stopButton.disabled = true;
  stopButton.textContent = "Stopping…";
  try {
    await fetch("/api/scan/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ job_id: state.jobId }) });
  } catch {
    stopButton.disabled = false;
    stopButton.textContent = "Stop scan";
  }
}

domainsInput.addEventListener("input", updateDomainCount);
filterInput.addEventListener("input", renderRows);
$("#clear-domains").addEventListener("click", () => { domainsInput.value = ""; updateDomainCount(); domainsInput.focus(); });
scanButton.addEventListener("click", scan);
stopButton.addEventListener("click", stopScan);
document.querySelectorAll(".view-tab").forEach((button) => button.addEventListener("click", () => switchView(button.dataset.view)));
historyList.addEventListener("click", (event) => {
  const button = event.target.closest("[data-open-history]");
  if (button) openHistory(button.dataset.openHistory);
});
$("#copy-emails").addEventListener("click", (event) => copyText([...new Set(visibleRows().map((row) => row.email))].join("\n"), event.currentTarget));
$("#copy-csv").addEventListener("click", (event) => copyText(asCSV(visibleRows()), event.currentTarget));
$("#history-copy-emails").addEventListener("click", (event) => copyText([...new Set(selectedHistoryRows().map((row) => row.email))].join("\n"), event.currentTarget));
$("#history-copy-csv").addEventListener("click", (event) => copyText(asCSV(selectedHistoryRows()), event.currentTarget));
$("#export-history").addEventListener("click", () => download(JSON.stringify(state.history, null, 2), "signal-scout-history.json", "application/json"));
$("#clear-history").addEventListener("click", () => {
  if (!state.history.length || !window.confirm("Clear all saved scan history from this browser?")) return;
  state.history = [];
  state.selectedHistoryId = null;
  historyDetail.hidden = true;
  persistHistory();
  renderHistory();
});
$("#download-menu").addEventListener("click", () => { downloadMenu.hidden = !downloadMenu.hidden; });
document.querySelectorAll("[data-format]").forEach((button) => button.addEventListener("click", () => {
  const rows = visibleRows();
  const format = button.dataset.format;
  const files = { csv: [asCSV(rows), "signal-scout-results.csv", "text/csv"], json: [JSON.stringify(rows, null, 2), "signal-scout-results.json", "application/json"], txt: [[...new Set(rows.map((row) => row.email))].join("\n"), "signal-scout-emails.txt", "text/plain"], md: [asMarkdown(rows), "signal-scout-results.md", "text/markdown"] };
  const [text, filename, type] = files[format];
  download(text, filename, type);
  downloadMenu.hidden = true;
}));
$("#history-download-menu").addEventListener("click", () => { historyDownloadMenu.hidden = !historyDownloadMenu.hidden; });
document.querySelectorAll("[data-history-format]").forEach((button) => button.addEventListener("click", () => {
  const rows = selectedHistoryRows();
  const format = button.dataset.historyFormat;
  const files = { csv: [asCSV(rows), "signal-scout-history-results.csv", "text/csv"], json: [JSON.stringify(rows, null, 2), "signal-scout-history-results.json", "application/json"], txt: [[...new Set(rows.map((row) => row.email))].join("\n"), "signal-scout-history-emails.txt", "text/plain"], md: [asMarkdown(rows), "signal-scout-history-results.md", "text/markdown"] };
  const [text, filename, type] = files[format];
  download(text, filename, type);
  historyDownloadMenu.hidden = true;
}));
document.addEventListener("click", (event) => { if (!event.target.closest("#download-menu") && !event.target.closest("#download-options")) downloadMenu.hidden = true; if (!event.target.closest("#history-download-menu") && !event.target.closest("#history-download-options")) historyDownloadMenu.hidden = true; });
loadHistory();
renderHistory();
updateDomainCount();
updateStats();
