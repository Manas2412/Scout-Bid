// Search box + Source and Status dropdowns.

const SOURCES = ["All", "GeM", "CPPP"];
const STATUSES = ["All", "New", "Updated", "Existing"];

export default function Filters({
  search,
  onSearchChange,
  source,
  onSourceChange,
  status,
  onStatusChange,
}) {
  return (
    <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
      <input
        type="text"
        value={search}
        onChange={(e) => onSearchChange(e.target.value)}
        placeholder="Search title or department…"
        className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-500 focus:outline-none sm:max-w-xs"
      />
      <Select label="Source" value={source} options={SOURCES} onChange={onSourceChange} />
      <Select label="Status" value={status} options={STATUSES} onChange={onStatusChange} />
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
