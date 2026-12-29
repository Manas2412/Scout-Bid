// Controlled vocabularies for the qualification UI.
//
// These MIRROR the backend's single source of truth in
// app/qualification/taxonomy.py (Tag, ValueBand, Decision, REASON_CODES). The
// API validates every submitted reason code against ALL_REASON_CODES, so these
// lists must stay in sync with taxonomy.py. Kept as plain constants (no extra
// endpoint) to keep the UI minimal per 06_UI_GUIDELINES.md.

// taxonomy.Tag
export const TAGS = [
  "PMU",
  "AI/ML",
  "GenAI",
  "Data",
  "Cloud",
  "Cybersecurity",
  "Consulting",
  "Enterprise Architecture",
  "Digital Transformation",
  "App/Platform Development",
  "Smart Governance",
];

// taxonomy.ValueBand
export const VALUE_BANDS = ["unknown", "<1Cr", "1-5Cr", "5-10Cr", "10Cr+"];

// taxonomy.Decision
export const DECISIONS = ["Pursue", "Drop", "Monitor"];

// taxonomy.REASON_CODES, grouped by the decision they justify.
export const REASON_CODES = {
  Pursue: [
    "strategic_client",
    "large_value",
    "strong_references",
    "existing_relationship",
    "favorable_eligibility",
  ],
  Drop: [
    "low_value",
    "unfavorable_eligibility",
    "non_core_domain",
    "jv_requirement",
    "excessive_competition",
    "geographic_limitation",
  ],
  Monitor: ["value_unconfirmed", "awaiting_corrigendum", "borderline_relevance"],
};

// Turn a snake_case reason code into a readable label.
export function humanizeCode(code) {
  return code.replace(/_/g, " ");
}
