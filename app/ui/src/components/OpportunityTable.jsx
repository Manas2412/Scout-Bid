// Opportunities table: Phase 1 tender columns plus Tags, Score (with a
// coverage% chip), and Decision. Clicking the score opens the breakdown panel.
// The "View" action preserves the Phase 1 behavior exactly (opens tender_url).

import DecisionBadge from "./DecisionBadge.jsx";
import TagPills from "./TagPills.jsx";

function formatScore(score) {
  if (score === null || score === undefined) return "—";
  return Math.round(score);
}

function ScoreCell({ qualification, onClick }) {
  const { provisional_score, coverage_pct } = qualification;
  return (
    <button
      type="button"
      onClick={onClick}
      className="group inline-flex items-center gap-1.5 rounded px-1 hover:bg-slate-100"
      title="View score breakdown"
    >
      <span className="text-base font-semibold text-slate-900 group-hover:underline">
        {formatScore(provisional_score)}
      </span>
      <span
        className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500"
        title="Data coverage — how much of the scoring model could be computed"
      >
        {coverage_pct}%
      </span>
    </button>
  );
}

export default function OpportunityTable({ items, onSelect }) {
  if (!items.length) return null;

  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="min-w-full divide-y divide-slate-200 text-sm">
        <thead className="bg-slate-100 text-slate-600">
          <tr>
            <th className="px-4 py-3 text-left font-semibold">Title</th>
            <th className="px-4 py-3 text-left font-semibold">Department</th>
            <th className="px-4 py-3 text-left font-semibold">Source</th>
            <th className="px-4 py-3 text-left font-semibold">Tags</th>
            <th className="px-4 py-3 text-left font-semibold">Score</th>
            <th className="px-4 py-3 text-left font-semibold">Decision</th>
            <th className="px-4 py-3 text-left font-semibold">Actions</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {items.map((opp) => {
            const { tender, qualification, latest_review } = opp;
            return (
              <tr key={tender.id} className="hover:bg-slate-50">
                <td className="max-w-md px-4 py-3 font-medium text-slate-900">
                  {tender.title}
                </td>
                <td className="px-4 py-3 text-slate-600">
                  {tender.department || "—"}
                </td>
                <td className="px-4 py-3 text-slate-600">{tender.source}</td>
                <td className="px-4 py-3">
                  <TagPills tags={qualification.tags} />
                </td>
                <td className="px-4 py-3">
                  <ScoreCell
                    qualification={qualification}
                    onClick={() => onSelect(opp)}
                  />
                </td>
                <td className="px-4 py-3">
                  {latest_review ? (
                    <DecisionBadge decision={latest_review.decision} />
                  ) : (
                    <DecisionBadge
                      decision={qualification.suggested_decision}
                      suggested
                    />
                  )}
                </td>
                <td className="px-4 py-3">
                  {tender.tender_url ? (
                    <a
                      href={tender.tender_url}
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
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
