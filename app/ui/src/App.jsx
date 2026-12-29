import { useCallback, useEffect, useState } from "react";
import {
  exportReviewsUrl,
  fetchLatestQualifyRun,
  fetchLatestRun,
  fetchOpportunities,
  fetchPortfolio,
  fetchStats,
  triggerQualify,
  triggerRefresh,
} from "./api.js";
import ExecutiveSummary from "./components/ExecutiveSummary.jsx";
import StatsCards from "./components/StatsCards.jsx";
import OpportunityFilters from "./components/OpportunityFilters.jsx";
import OpportunityTable from "./components/OpportunityTable.jsx";
import OpportunityPanel from "./components/OpportunityPanel.jsx";
import Pagination from "./components/Pagination.jsx";

const PAGE_SIZE = 25;
const POLL_INTERVAL_MS = 1500;
const POLL_MAX_ATTEMPTS = 40;
const SORT = "-provisional_score";

// "All" in the UI means "no filter" to the API.
const asFilter = (value) => (value === "All" ? undefined : value);

export default function App() {
  const [tag, setTag] = useState("All");
  const [valueBand, setValueBand] = useState("All");
  const [decision, setDecision] = useState("All");
  const [minScore, setMinScore] = useState(0);
  const [page, setPage] = useState(1);

  const [data, setData] = useState({ items: [], total: 0 });
  const [stats, setStats] = useState(null);
  const [portfolio, setPortfolio] = useState(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [qualifying, setQualifying] = useState(false);
  const [message, setMessage] = useState("");
  const [selected, setSelected] = useState(null);

  const loadStats = useCallback(async () => {
    try {
      const [s, p] = await Promise.all([fetchStats(), fetchPortfolio()]);
      setStats(s);
      setPortfolio(p);
    } catch {
      /* stats are non-critical; ignore transient errors */
    }
  }, []);

  const loadOpportunities = useCallback(async () => {
    setLoading(true);
    try {
      const result = await fetchOpportunities({
        tag: asFilter(tag),
        valueBand: asFilter(valueBand),
        decision: asFilter(decision),
        minScore: minScore > 0 ? minScore : undefined,
        sort: SORT,
        page,
        pageSize: PAGE_SIZE,
      });
      setData(result);
    } catch {
      setMessage("Failed to load opportunities.");
    } finally {
      setLoading(false);
    }
  }, [tag, valueBand, decision, minScore, page]);

  // Reset to page 1 whenever a filter changes.
  useEffect(() => {
    setPage(1);
  }, [tag, valueBand, decision, minScore]);

  useEffect(() => {
    loadOpportunities();
  }, [loadOpportunities]);

  useEffect(() => {
    loadStats();
  }, [loadStats]);

  const pollUntil = useCallback(async (fetchRun) => {
    for (let attempt = 0; attempt < POLL_MAX_ATTEMPTS; attempt += 1) {
      await new Promise((r) => setTimeout(r, POLL_INTERVAL_MS));
      try {
        const run = await fetchRun();
        if (run.status === "completed") return;
      } catch {
        /* keep polling; the run report may not be ready yet */
      }
    }
  }, []);

  const onRefresh = useCallback(async () => {
    setMessage("");
    setRefreshing(true);
    try {
      await triggerRefresh();
      await pollUntil(fetchLatestRun);
      await Promise.all([loadStats(), loadOpportunities()]);
      setMessage("Discovery complete. Click Qualify to score new tenders.");
    } catch (err) {
      setMessage(
        err.status === 409 ? "A sync is already running." : "Failed to start sync."
      );
    } finally {
      setRefreshing(false);
    }
  }, [pollUntil, loadStats, loadOpportunities]);

  const onQualify = useCallback(async () => {
    setMessage("");
    setQualifying(true);
    try {
      await triggerQualify();
      await pollUntil(fetchLatestQualifyRun);
      await Promise.all([loadStats(), loadOpportunities()]);
      setMessage("Qualification complete.");
    } catch (err) {
      setMessage(
        err.status === 409
          ? "A qualification run is already in progress."
          : "Failed to start qualification."
      );
    } finally {
      setQualifying(false);
    }
  }, [pollUntil, loadStats, loadOpportunities]);

  // Reflect a saved review on the affected row (and the open panel).
  const onReviewed = useCallback((tenderId, review) => {
    setData((prev) => ({
      ...prev,
      items: prev.items.map((opp) =>
        opp.tender.id === tenderId ? { ...opp, latest_review: review } : opp
      ),
    }));
    setSelected((prev) =>
      prev && prev.tender.id === tenderId
        ? { ...prev, latest_review: review }
        : prev
    );
  }, []);

  const busy = refreshing || qualifying;

  return (
    <div className="mx-auto max-w-6xl px-4 py-8">
      <header className="mb-6 flex items-center justify-between">
        <h1 className="text-2xl font-bold text-slate-900">Bid Discovery Dashboard</h1>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRefresh}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-md border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            {refreshing && (
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-400 border-t-transparent" />
            )}
            {refreshing ? "Syncing…" : "Refresh"}
          </button>
          <button
            type="button"
            onClick={onQualify}
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60"
          >
            {qualifying && (
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
            )}
            {qualifying ? "Qualifying…" : "Qualify"}
          </button>
        </div>
      </header>

      <div className="mb-6">
        <StatsCards stats={stats} />
      </div>

      <ExecutiveSummary portfolio={portfolio} />

      {message && (
        <div className="mb-4 rounded-md bg-slate-100 px-4 py-2 text-sm text-slate-700">
          {message}
        </div>
      )}

      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <OpportunityFilters
          tag={tag}
          onTagChange={setTag}
          valueBand={valueBand}
          onValueBandChange={setValueBand}
          decision={decision}
          onDecisionChange={setDecision}
          minScore={minScore}
          onMinScoreChange={setMinScore}
        />
        <a
          href={exportReviewsUrl("csv")}
          className="whitespace-nowrap text-sm font-medium text-blue-600 hover:underline"
          download
        >
          Export reviews (CSV)
        </a>
      </div>

      <div className="mb-3">
        {data.items.length ? (
          <OpportunityTable items={data.items} onSelect={setSelected} />
        ) : (
          !loading && (
            <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-slate-500">
              <p className="font-medium text-slate-600">
                No qualified opportunities in this batch
              </p>
              <p className="mt-1 text-sm">
                The eligibility gate filters out-of-scope tenders (this is expected,
                not an error). Run <span className="font-medium">Refresh</span> then{" "}
                <span className="font-medium">Qualify</span>, or relax the filters
                above.
              </p>
            </div>
          )
        )}
      </div>

      <Pagination
        page={page}
        pageSize={PAGE_SIZE}
        total={data.total}
        onPageChange={setPage}
      />

      {loading && (
        <p className="mt-3 text-center text-sm text-slate-400">Loading…</p>
      )}

      {selected && (
        <OpportunityPanel
          opportunity={selected}
          onClose={() => setSelected(null)}
          onReviewed={onReviewed}
        />
      )}
    </div>
  );
}
