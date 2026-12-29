// Three summary cards plus a "last sync" line.

function Card({ label, value }) {
  return (
    <div className="flex-1 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <div className="text-sm font-medium text-slate-500">{label}</div>
      <div className="mt-1 text-3xl font-semibold text-slate-900">{value}</div>
    </div>
  );
}

function formatLastRun(iso) {
  if (!iso) return "No sync yet";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return `Last sync: ${d.toLocaleString()}`;
}

export default function StatsCards({ stats }) {
  return (
    <section>
      <div className="flex flex-col gap-4 sm:flex-row">
        <Card label="Total Tenders" value={stats?.total_tenders ?? "—"} />
        <Card label="New Today" value={stats?.new_today ?? "—"} />
        <Card label="Updated Today" value={stats?.updated_today ?? "—"} />
      </div>
      <p className="mt-2 text-xs text-slate-500">
        {formatLastRun(stats?.last_run_at)}
      </p>
    </section>
  );
}
