// Slide-over panel for one opportunity: summary + key extracted fields +
// external links (Phase 1 view behavior, unchanged), the score breakdown
// (deferred/insufficient params greyed as "Needs EY data"), and the review
// control (Decision + reason codes + remarks) that POSTs to the review endpoint.

import { useMemo, useState } from "react";
import { submitReview } from "../api.js";
import { DECISIONS, REASON_CODES, humanizeCode } from "../constants.js";
import DecisionBadge from "./DecisionBadge.jsx";
import TagPills from "./TagPills.jsx";

function formatInr(value) {
  if (value === null || value === undefined) return "Not published";
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(value);
}

function pct(weight) {
  return `${Math.round(weight * 100)}%`;
}

function BreakdownRow({ item }) {
  const computed = item.status === "computed" && item.raw_score !== null;
  const contribution = computed ? Math.round(item.raw_score * item.weight) : null;
  return (
    <tr className={computed ? "" : "text-slate-400"}>
      <td className="py-2 pr-3 align-top">
        <div className="font-medium">{item.parameter}</div>
        <div className="text-xs text-slate-400">{item.rationale}</div>
      </td>
      <td className="py-2 pr-3 text-right align-top tabular-nums">{pct(item.weight)}</td>
      <td className="py-2 pr-3 text-right align-top tabular-nums">
        {computed ? Math.round(item.raw_score) : <span>Needs EY data</span>}
      </td>
      <td className="py-2 text-right align-top tabular-nums">
        {computed ? contribution : "—"}
      </td>
    </tr>
  );
}

function Field({ label, children }) {
  return (
    <div>
      <div className="text-xs font-medium uppercase tracking-wide text-slate-400">
        {label}
      </div>
      <div className="text-sm text-slate-700">{children}</div>
    </div>
  );
}

export default function OpportunityPanel({ opportunity, onClose, onReviewed }) {
  const { tender, qualification, latest_review } = opportunity;

  const [decision, setDecision] = useState(
    latest_review?.decision || qualification.suggested_decision || "Monitor"
  );
  const [selected, setSelected] = useState(
    () => new Set(latest_review?.reason_codes || [])
  );
  const [remarks, setRemarks] = useState(latest_review?.remarks || "");
  const [reviewer, setReviewer] = useState(latest_review?.reviewer || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  const availableCodes = REASON_CODES[decision] || [];

  const toggleCode = (code) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
  };

  // Only submit reason codes valid for the chosen decision (the API rejects
  // codes outside its controlled vocabulary).
  const codesToSubmit = useMemo(
    () => availableCodes.filter((c) => selected.has(c)),
    [availableCodes, selected]
  );

  const onSave = async () => {
    setSaving(true);
    setError("");
    setSaved(false);
    try {
      const review = await submitReview(tender.id, {
        decision,
        reasonCodes: codesToSubmit,
        remarks,
        reviewer,
      });
      setSaved(true);
      onReviewed(tender.id, review);
    } catch (err) {
      setError(
        err.status === 422
          ? "Invalid review (check reason codes)."
          : "Failed to save review."
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <div
        className="absolute inset-0 bg-slate-900/30"
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className="relative z-50 flex h-full w-full max-w-xl flex-col overflow-y-auto bg-white shadow-xl">
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">{tender.title}</h2>
            <p className="mt-0.5 text-sm text-slate-500">
              {tender.source} · {tender.department || "—"}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md px-2 py-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            aria-label="Close"
          >
            ✕
          </button>
        </header>

        <div className="space-y-6 px-6 py-5">
          {/* Summary + key extracted fields */}
          {qualification.summary && (
            <p className="rounded-md bg-slate-50 px-3 py-2 text-sm text-slate-600">
              {qualification.summary}
            </p>
          )}

          <div className="grid grid-cols-2 gap-4">
            <Field label="Provisional score">
              <span className="text-2xl font-semibold text-slate-900">
                {qualification.provisional_score === null
                  ? "—"
                  : Math.round(qualification.provisional_score)}
              </span>
              <span className="ml-2 rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500">
                {qualification.coverage_pct}% coverage
              </span>
            </Field>
            <Field label="Suggested / decision">
              {latest_review ? (
                <DecisionBadge decision={latest_review.decision} />
              ) : (
                <DecisionBadge decision={qualification.suggested_decision} suggested />
              )}
            </Field>
            <Field label="Tags">
              <TagPills tags={qualification.tags} max={6} />
            </Field>
            <Field label="Value">
              {formatInr(qualification.value_numeric)}{" "}
              <span className="text-slate-400">({qualification.value_band})</span>
            </Field>
            <Field label="EMD">{qualification.emd || "—"}</Field>
            <Field label="Location">{qualification.location || "—"}</Field>
            <Field label="Eligibility">
              {qualification.eligibility_pass ? (
                <span className="text-green-700">Passed</span>
              ) : (
                <span className="text-slate-500">
                  Gated · {qualification.gate_reason || "—"}
                </span>
              )}
            </Field>
            <Field label="Links">
              {tender.tender_url ? (
                <a
                  href={tender.tender_url}
                  target="_blank"
                  rel="noreferrer"
                  className="font-medium text-blue-600 hover:underline"
                >
                  View tender
                </a>
              ) : (
                "—"
              )}
              {tender.document_url ? (
                <>
                  {" · "}
                  <a
                    href={tender.document_url}
                    target="_blank"
                    rel="noreferrer"
                    className="font-medium text-blue-600 hover:underline"
                  >
                    Document
                  </a>
                </>
              ) : null}
            </Field>
          </div>

          {/* Score breakdown */}
          <section>
            <h3 className="mb-2 text-sm font-semibold text-slate-700">
              Score breakdown
            </h3>
            <table className="w-full text-sm">
              <thead className="text-xs uppercase tracking-wide text-slate-400">
                <tr>
                  <th className="py-1 text-left font-medium">Parameter</th>
                  <th className="py-1 text-right font-medium">Weight</th>
                  <th className="py-1 text-right font-medium">Sub-score</th>
                  <th className="py-1 text-right font-medium">Contribution</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {qualification.score_breakdown.map((item) => (
                  <BreakdownRow key={item.parameter} item={item} />
                ))}
              </tbody>
            </table>
            <p className="mt-2 text-xs text-slate-400">
              Greyed parameters are deferred to Increment 2 (need EY data or the
              tender document); the provisional score is renormalized over the
              computed weight.
            </p>
          </section>

          {/* Review control */}
          <section className="rounded-lg border border-slate-200 p-4">
            <h3 className="mb-3 text-sm font-semibold text-slate-700">
              Record a decision
            </h3>

            <label className="mb-3 flex items-center gap-2 text-sm text-slate-600">
              Decision
              <select
                value={decision}
                onChange={(e) => setDecision(e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1.5 text-sm focus:border-slate-500 focus:outline-none"
              >
                {DECISIONS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </label>

            <div className="mb-3">
              <div className="mb-1 text-sm text-slate-600">Reason codes</div>
              <div className="flex flex-wrap gap-2">
                {availableCodes.map((code) => {
                  const checked = selected.has(code);
                  return (
                    <button
                      key={code}
                      type="button"
                      onClick={() => toggleCode(code)}
                      className={`rounded-full border px-2.5 py-1 text-xs font-medium ${
                        checked
                          ? "border-slate-900 bg-slate-900 text-white"
                          : "border-slate-300 text-slate-600 hover:border-slate-500"
                      }`}
                    >
                      {humanizeCode(code)}
                    </button>
                  );
                })}
              </div>
            </div>

            <textarea
              value={remarks}
              onChange={(e) => setRemarks(e.target.value)}
              placeholder="Remarks (free text)…"
              rows={2}
              className="mb-3 w-full rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-500 focus:outline-none"
            />

            <div className="flex items-center gap-3">
              <input
                type="text"
                value={reviewer}
                onChange={(e) => setReviewer(e.target.value)}
                placeholder="Reviewer (initials)"
                className="w-36 rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={onSave}
                disabled={saving}
                className="inline-flex items-center gap-2 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60"
              >
                {saving ? "Saving…" : "Save decision"}
              </button>
              {saved && <span className="text-sm text-green-700">Saved ✓</span>}
              {error && <span className="text-sm text-red-600">{error}</span>}
            </div>
          </section>
        </div>
      </aside>
    </div>
  );
}
