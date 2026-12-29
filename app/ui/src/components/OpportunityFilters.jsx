// Filters for the opportunities view: Tag, Value band, Decision, and a
// min-score slider. "All" means "no filter" (handled by the caller).

import { DECISIONS, TAGS, VALUE_BANDS } from "../constants.js";

export default function OpportunityFilters({
  tag,
  onTagChange,
  valueBand,
  onValueBandChange,
  decision,
  onDecisionChange,
  minScore,
  onMinScoreChange,
}) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-center">
      <Select
        label="Tag"
        value={tag}
        options={["All", ...TAGS]}
        onChange={onTagChange}
      />
      <Select
        label="Value"
        value={valueBand}
        options={["All", ...VALUE_BANDS]}
        onChange={onValueBandChange}
      />
      <Select
        label="Decision"
        value={decision}
        options={["All", ...DECISIONS]}
        onChange={onDecisionChange}
      />
      <label className="flex items-center gap-2 text-sm text-slate-600">
        Min score
        <input
          type="range"
          min="0"
          max="100"
          step="5"
          value={minScore}
          onChange={(e) => onMinScoreChange(Number(e.target.value))}
          className="align-middle"
        />
        <span className="w-8 tabular-nums text-slate-700">{minScore}</span>
      </label>
    </div>
  );
}

function Select({ label, value, options, onChange }) {
  return (
    <label className="flex items-center gap-2 text-sm text-slate-600">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-md border border-slate-300 px-2 py-2 text-sm focus:border-slate-500 focus:outline-none"
      >
        {options.map((opt) => (
          <option key={opt} value={opt}>
            {opt}
          </option>
        ))}
      </select>
    </label>
  );
}
