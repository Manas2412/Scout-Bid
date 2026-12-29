// Thin API client for the Bid Discovery backend. All calls go through the Vite
// dev proxy (/api -> FastAPI), so no backend host is hardcoded here.

const BASE = "/api/v1";

async function request(path, options) {
  const res = await fetch(`${BASE}${path}`, options);
  if (!res.ok) {
    const error = new Error(`Request failed: ${res.status}`);
    error.status = res.status;
    throw error;
  }
  return res.json();
}

export function fetchTenders({ q, source, status, sort, page, pageSize }) {
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (source) params.set("source", source);
  if (status) params.set("status", status);
  if (sort) params.set("sort", sort);
  if (page) params.set("page", page);
  if (pageSize) params.set("page_size", pageSize);
  return request(`/tenders?${params.toString()}`);
}

export function fetchStats() {
  return request("/stats");
}

export function fetchLatestRun() {
  return request("/runs/latest");
}

export function triggerRefresh() {
  return request("/refresh", { method: "POST" });
}

// --------------------------------------------------------------------------- //
// Phase 2 — qualification & review
// --------------------------------------------------------------------------- //

export function triggerQualify() {
  return request("/qualify", { method: "POST" });
}

export function fetchLatestQualifyRun() {
  return request("/qualify/latest");
}

export function fetchPortfolio({ upcomingDays } = {}) {
  const params = new URLSearchParams();
  if (upcomingDays) params.set("upcoming_days", upcomingDays);
  const query = params.toString();
  return request(`/portfolio${query ? `?${query}` : ""}`);
}

export function fetchOpportunities({
  source,
  tag,
  valueBand,
  decision,
  minScore,
  includeGated,
  sort,
  page,
  pageSize,
}) {
  const params = new URLSearchParams();
  if (source) params.set("source", source);
  if (tag) params.set("tag", tag);
  if (valueBand) params.set("value_band", valueBand);
  if (decision) params.set("decision", decision);
  if (minScore) params.set("min_score", minScore);
  if (includeGated) params.set("include_gated", "true");
  if (sort) params.set("sort", sort);
  if (page) params.set("page", page);
  if (pageSize) params.set("page_size", pageSize);
  return request(`/opportunities?${params.toString()}`);
}

export function submitReview(tenderId, { decision, reasonCodes, remarks, reviewer }) {
  return request(`/opportunities/${tenderId}/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      decision,
      reason_codes: reasonCodes,
      remarks,
      reviewer,
    }),
  });
}

// A plain link target (the browser downloads it); not a fetch() call.
export function exportReviewsUrl(fmt = "csv") {
  return `${BASE}/export/reviews?fmt=${fmt}`;
}
