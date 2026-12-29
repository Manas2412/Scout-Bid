"""Rule-based extraction of EMD, location, and estimated value from tender text.

Deterministic first pass (Increment 2, part A) — no LLM. Portals phrase these
fields inconsistently, so we match a handful of common labels and capture the
value that follows. Returns ``""`` / ``None`` when nothing matches (never
guesses); an LLM second pass can refine these later without changing the
interface (see engineering_docs/08_PHASE2_PLAN.md §4, §5.2). The estimated-value
parser (Increment 3) exists because IT-services listings rarely publish a value
but the tender *document* usually states one — recovering it lets the Financial
sub-score compute instead of staying deferred (DECISIONS D29).
"""

from __future__ import annotations

import re

from app.services.value_parser import parse_value_to_inr

# Amount like "Rs. 5,00,000", "₹ 5000", "INR 1,00,000.00", optional lakh/crore.
_AMOUNT = r"(?:₹|rs\.?|inr)\s?[\d,]+(?:\.\d+)?(?:\s?(?:lakhs?|crores?|cr))?"

# Allow a short word gap ("EMD amount is Rs. ...") but never cross a sentence
# boundary (period) or newline into an unrelated figure.
_EMD_AMOUNT_RE = re.compile(
    rf"(?:emd|earnest\s+money(?:\s+deposit)?)[^\n.]{{0,40}}?({_AMOUNT})",
    re.IGNORECASE,
)
# "EMD: Nil" / "EMD Exempted" / "EMD - NA".
_EMD_NIL_RE = re.compile(
    r"(?:emd|earnest\s+money(?:\s+deposit)?)[^\n]{0,20}?\b(nil|exempt(?:ed)?|n\.?a\.?)\b",
    re.IGNORECASE,
)

_LOCATION_RE = re.compile(
    r"(?:location(?:\s+of\s+work)?|place\s+of\s+(?:work|supply|performance)"
    r"|delivery\s+location)\s*[:\-]\s*([^\n]+)",
    re.IGNORECASE,
)

_MAX_EMD = 128
_MAX_LOCATION = 256

# --- estimated value (Increment 3) --------------------------------------- #

# A money amount that is unambiguously currency: it carries a ₹/Rs/INR marker
# OR a crore/lakh magnitude word. Bare integers are deliberately NOT matched so
# quantities, dates, clause numbers, and EMD figures nearby are not mistaken for
# the contract value (that precision is why matching is label-anchored below).
_MONEY = (
    r"(?:"
    r"(?:₹|rs\.?|inr)\s?[\d,]+(?:\.\d+)?(?:\s?(?:lakhs?|lacs?|crores?|cr))?"
    r"|[\d,]+(?:\.\d+)?\s?(?:lakhs?|lacs?|crores?|cr)"
    r")"
)

# Labels a tender uses for its headline value. Word-boundaried; ordered widest
# first. "budget" is included but kept specific enough to avoid boilerplate.
_VALUE_LABELS = (
    r"(?:"
    r"estimated\s+(?:value|cost|amount|contract\s+value|price|budget)"
    r"|estimated\s+cost\s+of\s+work"
    r"|tender\s+value"
    r"|(?:estimated\s+)?contract\s+value"
    r"|approximate\s+value"
    r"|value\s+of\s+(?:work|contract|procurement)"
    r"|project\s+cost"
    r"|budgetary\s+(?:estimate|provision|cost)"
    r"|estimated\s+budget"
    r")"
)

# Label, then the amount within a short same-line-ish gap (no sentence/newline
# crossing), mirroring the EMD matcher's discipline.
_VALUE_RE = re.compile(
    rf"{_VALUE_LABELS}[^\n.]{{0,40}}?({_MONEY})",
    re.IGNORECASE,
)

# Strong, unambiguous value fields — chiefly GeM's "/ Estimated Bid Value", where
# the amount is a **bare number on the next line** (PDF tables linearize the label
# and its value onto separate lines, e.g. "Estimated Bid Value ⏎ 124235.1"). For
# these labels a bare number immediately following IS the value, so we tolerate a
# short cross-newline gap and an amount with no ₹/crore marker. Tried before the
# currency-anchored matcher so the real field wins over any boilerplate figure.
_STRONG_VALUE_LABELS = (
    r"(?:"
    r"estimated\s+bid\s+value"
    r"|estimated\s+tender\s+value"
    r"|estimated\s+value"
    r"|estimated\s+cost(?:\s+of\s+work)?"
    r"|tender\s+value"
    r"|contract\s+value"
    r")"
)
# Optional currency, a number (Indian/Western grouping, optional decimal), and an
# optional crore/lakh unit. The gap ``[^\d₹]{0,40}?`` is lazy and skips only
# non-digit filler (labels' "in INR (Inclusive of all taxes)", Hindi, newlines).
_STRONG_VALUE_RE = re.compile(
    rf"{_STRONG_VALUE_LABELS}"
    r"[^\d₹]{0,40}?"
    r"(₹|rs\.?|inr)?\s*([\d][\d,]*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?)?",
    re.IGNORECASE,
)
# A bare number (no ₹ and no crore/lakh unit) below this is treated as a stray
# count/percent next to a label, not a rupee value (e.g. "contract value up to 25
# percent"). Real bare estimated values on the portals are ≥ this.
_MIN_BARE_VALUE = 1000


def parse_emd(text: str) -> str:
    """Extract the EMD as a normalized string, or ``""`` if not found."""
    if not text:
        return ""
    match = _EMD_AMOUNT_RE.search(text)
    if match:
        return _clean(match.group(1))[:_MAX_EMD]
    nil = _EMD_NIL_RE.search(text)
    if nil:
        return "Nil"
    return ""


def parse_location(text: str) -> str:
    """Extract the work/delivery location, or ``""`` if not found."""
    if not text:
        return ""
    match = _LOCATION_RE.search(text)
    if not match:
        return ""
    # Stop at obvious separators that signal the next field.
    value = re.split(r"\s{2,}|\||;", match.group(1))[0]
    return _clean(value)[:_MAX_LOCATION]


def parse_document_value(text: str) -> tuple[int | None, str]:
    """Extract the tender's estimated/contract value from document text.

    Rule-based and label-anchored: finds a labelled headline value (estimated
    value/cost, tender/contract value, budget, …) followed by a currency amount,
    and converts it to whole rupees via the shared value parser. Returns
    ``(value_numeric, evidence)`` where ``evidence`` is the matched amount string,
    or ``(None, "")`` when no labelled value is present — the caller then falls
    back to the LLM, and finally leaves the value unknown (never fabricated).
    """
    if not text:
        return None, ""

    # 1) Strong labels (GeM "Estimated Bid Value", etc.) — amount may be a bare
    # number on the next line; take the first that parses to a real figure.
    for m in _STRONG_VALUE_RE.finditer(text):
        currency, number, unit = m.group(1), m.group(2), m.group(3)
        amount = f"{number} {unit}" if unit else number
        numeric = parse_value_to_inr(amount)
        if numeric is None:
            continue
        if not currency and not unit and numeric < _MIN_BARE_VALUE:
            continue  # a stray count/percent beside a label, not a rupee value
        start = m.start(1) if currency else m.start(2)
        end = m.end(3) if unit else m.end(2)
        return numeric, _clean(text[start:end])

    # 2) Currency-anchored labels on the same line (worded ₹/Cr/Lakh amounts).
    for m in _VALUE_RE.finditer(text):
        amount = _clean(m.group(1))
        numeric = parse_value_to_inr(amount)
        if numeric is not None:
            return numeric, amount
    return None, ""


def _clean(value: str) -> str:
    """Collapse whitespace and trim surrounding punctuation."""
    return re.sub(r"\s+", " ", value).strip(" .,-–—")
