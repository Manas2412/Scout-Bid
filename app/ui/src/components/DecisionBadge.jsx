// Decision pill. `suggested` renders the model's suggested decision in a muted,
// dashed style to distinguish it from a human-saved decision.

const STYLES = {
  Pursue: "bg-green-100 text-green-800",
  Monitor: "bg-amber-100 text-amber-800",
  Drop: "bg-slate-200 text-slate-700",
};

export default function DecisionBadge({ decision, suggested = false }) {
  if (!decision) return <span className="text-slate-400">—</span>;
  const style = STYLES[decision] || STYLES.Drop;
  if (suggested) {
    return (
      <span
        className="inline-block rounded-full border border-dashed border-slate-300 px-2.5 py-0.5 text-xs font-medium text-slate-500"
        title="Model-suggested decision (no human review yet)"
      >
        {decision}
      </span>
    );
  }
  return (
    <span
      className={`inline-block rounded-full px-2.5 py-0.5 text-xs font-medium ${style}`}
    >
      {decision}
    </span>
  );
}
