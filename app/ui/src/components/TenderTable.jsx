// Tender table with sortable date columns, status badges, and a View action.

import StatusBadge from "./StatusBadge.jsx";

function formatDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString();
}

function SortHeader({ label, column, sort, onSortChange }) {
  const isActive = sort === column || sort === `-${column}`;
  const descending = sort === `-${column}`;
  const next = isActive && descending ? column : `-${column}`;
  const arrow = isActive ? (descending ? " ↓" : " ↑") : "";
  return (
    <th className="px-4 py-3 text-left font-semibold">
      <button
        type="button"
        onClick={() => onSortChange(next)}
        className="hover:text-slate-900"
      >
        {label}
        {arrow}
      </button>
    </th>
  );
}

export default function TenderTable({ items, sort, onSortChange }) {
  if (!items.length) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-slate-500">
        No tenders found. Click <span className="font-medium">Refresh</span> to
        discover tenders.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-100 text-slate-600">
          <tr>
            <th className="px-4 py-3 text-left font-semibold">Title</th>
            <th className="px-4 py-3 text-left font-semibold">Department</th>
            <th className="px-4 py-3 text-left font-semibold">Source</th>
            <SortHeader
              label="Published"
              column="published_date"
              sort={sort}
              onSortChange={onSortChange}
            />
            <SortHeader
              label="Closing"
              column="closing_date"
              sort={sort}
              onSortChange={onSortChange}
            />
            <th className="px-4 py-3 text-left font-semibold">Status</th>
            <th className="px-4 py-3 text-left font-semibold">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {items.map((t) => (
            <tr key={t.id} className="hover:bg-slate-50">
              <td className="max-w-md px-4 py-3 font-medium text-slate-900">
                {t.title}
              </td>
              <td className="px-4 py-3 text-slate-600">{t.department || "—"}</td>
              <td className="px-4 py-3 text-slate-600">{t.source}</td>
              <td className="px-4 py-3 text-slate-600">
                {formatDate(t.published_date)}
              </td>
              <td className="px-4 py-3 text-slate-600">
                {formatDate(t.closing_date)}
              </td>
              <td className="px-4 py-3">
                <StatusBadge status={t.status} />
              </td>
              <td className="px-4 py-3">
                {t.tender_url ? (
                  <a
                    href={t.tender_url}
                    target="_blank"
                    rel="noreferrer"
                    className="font-medium text-blue-600 hover:underline"
                  >
                    View
                  </a>
                ) : (
                  "—"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
