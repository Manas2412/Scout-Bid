// Status pill: New (green), Updated (yellow), Existing (gray).

const STYLES = {
  New: "bg-green-100 text-green-800",
  Updated: "bg-yellow-100 text-yellow-800",
  Existing: "bg-slate-100 text-slate-600",
};

export default function StatusBadge({ status }) {
  const style = STYLES[status] || STYLES.Existing;
  return (
    <span
      className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${style}`}
    >
      {status || "—"}
    </span>
  );
}
