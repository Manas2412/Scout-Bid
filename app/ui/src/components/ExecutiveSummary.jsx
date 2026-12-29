// Lightweight executive rollup of the qualified pipeline. Intentionally small
// per 06_UI_GUIDELINES: three stat figures plus two count breakdowns drawn as
// pure-CSS bars (no chart library, no heavy visuals).

// Format whole rupees as a compact ₹ Cr / ₹ L / ₹ string.
function formatInr(rupees) {
  if (!rupees) return "₹0";
  if (rupees >= 10000000) return `₹${(rupees / 10000000).toFixed(2)} Cr`;
  if (rupees >= 100000) return `₹${(rupees / 100000).toFixed(2)} L`;
  return `₹${rupees.toLocaleString("en-IN")}`;
}

function Stat({ label, value, hint }) {
  return (
    <div className="flex-1 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">
        {label}
      </div>
      <div className="mt-1 text-2xl font-semibold text-slate-900">{value}</div>
      {hint && <div className="mt-0.5 text-xs text-slate-400">{hint}</div>}
    </div>
  );
}

// A compact horizontal bar list. `items` is [{key, count}], already sorted.
function BreakdownBars({ title, items }) {
  const max = items.reduce((m, it) => Math.max(m, it.count), 0) || 1;
  return (
    <div className="flex-1 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
      <div className="mb-2 text-xs font-medium uppercase tracking-wide text-slate-500">
        {title}
      </div>
      {items.length === 0 ? (
        <p className="text-sm text-slate-400">No data yet</p>
      ) : (
        <ul className="space-y-1.5">
          {items.map((it) => (
            <li key={it.key} className="flex items-center gap-2 text-sm">
              <span className="w-40 shrink-0 truncate text-slate-600" title={it.key}>
                {it.key}
              </span>
              <span className="relative h-4 flex-1 overflow-hidden rounded bg-slate-100">
                <span
                  className="absolute inset-y-0 left-0 rounded bg-slate-400"
                  style={{ width: `${(it.count / max) * 100}%` }}
                />
              </span>
              <span className="w-8 shrink-0 text-right font-medium text-slate-700">
                {it.count}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function ExecutiveSummary({ portfolio }) {
  if (!portfolio) return null;
  const {
    total_qualified = 0,
    pipeline_value_pursue = 0,
    pursue_count = 0,
    upcoming_closings = 0,
    upcoming_window_days = 30,
    by_tag = [],
    by_value_band = [],
  } = portfolio;

  return (
    <section className="mb-6 rounded-xl border border-slate-200 bg-slate-50 p-4">
      <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-600">
        Executive Summary
      </h2>
      <div className="mb-3 flex flex-col gap-3 sm:flex-row">
        <Stat label="Qualified" value={total_qualified} hint="passed the gate" />
        <Stat
          label="Pipeline Value"
          value={formatInr(pipeline_value_pursue)}
          hint={`${pursue_count} marked Pursue`}
        />
        <Stat
          label="Closing Soon"
          value={upcoming_closings}
          hint={`within ${upcoming_window_days} days`}
        />
      </div>
      <div className="flex flex-col gap-3 sm:flex-row">
        <BreakdownBars title="By Tag" items={by_tag} />
        <BreakdownBars title="By Value Band" items={by_value_band} />
      </div>
    </section>
  );
}
