// A compact row of domain-tag chips. Shows up to `max` tags, then "+N".

export default function TagPills({ tags = [], max = 3 }) {
  if (!tags.length) {
    return <span className="text-slate-400">—</span>;
  }
  const shown = tags.slice(0, max);
  const extra = tags.length - shown.length;
  return (
    <span className="flex flex-wrap gap-1">
      {shown.map((tag) => (
        <span
          key={tag}
          className="inline-block rounded bg-blue-50 px-1.5 py-0.5 text-xs font-medium text-blue-700"
        >
          {tag}
        </span>
      ))}
      {extra > 0 && (
        <span className="inline-block rounded bg-slate-100 px-1.5 py-0.5 text-xs text-slate-500">
          +{extra}
        </span>
      )}
    </span>
  );
}
