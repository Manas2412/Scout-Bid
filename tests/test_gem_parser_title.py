"""GeM title-robustness tests (Phase 1 parser fix).

Covers full-title capture over clipped text, UTF-8 decoding of Unicode item
names, tagging a genuine in-scope item from the title, and the bid-document
fallback for the rare case the listing HTML lacks the full title.
"""

from __future__ import annotations

from app.parsers.gem_parser import extract_gem_item_field, parse_gem_pages
from app.services.classifier import Classifier

BASE = "https://bidplus.gem.gov.in"


def _card(items_inner: str, *, doc_id: str = "9236908") -> str:
    """Build a minimal GeM bid card whose Items value is ``items_inner``."""
    return f"""
    <div class="card">
      <div class="block_header">
        <a class="bid_no_hover" href="showbidDocument/{doc_id}">GEM/2026/B/1</a>
      </div>
      <div class="card-body"><div class="row">
        <div class="col-md-4">
          <div class="row"><strong>Items:</strong> {items_inner}</div>
          <div class="row"><strong>Quantity:</strong> 1</div>
        </div>
        <div class="col-md-5">
          <div class="row"><strong>Department Name And Address:</strong></div>
          <div class="row">Ministry of Defence<br/>Department of Military Affairs</div>
        </div>
        <div class="col-md-3">
          <div class="row"><strong>Start Date:</strong> 29-07-2026 9:00 AM</div>
          <div class="row"><strong>End Date:</strong> 30-07-2026 9:54 AM</div>
        </div>
      </div></div>
    </div>
    """


def _title(html_or_bytes, resolver=None) -> str:
    records = parse_gem_pages(
        [html_or_bytes], source="GeM", base_url=BASE, document_resolver=resolver
    )
    assert records, "expected one parsed card"
    return records[0]["title"]


# --- full-title capture over clipped text -------------------------------- #


def test_full_title_from_attribute_over_clipped_text() -> None:
    full = "Cyber Security Audit - Security Operations Center (SOC) Services"
    html = _card(f'<span title="{full}">Cyber Security Audit - Securit...</span>')
    title = _title(html)
    assert title == full
    assert not title.endswith("...")


def test_full_title_from_aria_label() -> None:
    full = "Retiblue Trypan Blue 0.1% Ophthalmic Solution 5ml"
    html = _card(f'<span aria-label="{full}">Retiblue Trypan blue 0 point 1...</span>')
    assert _title(html) == full


# --- UTF-8 decoding ------------------------------------------------------- #


def test_unicode_item_name_decodes_from_str() -> None:
    html = _card("मिर्च (लाल मिर्च)")
    assert _title(html) == "मिर्च (लाल मिर्च)"


def test_unicode_item_name_decodes_from_bytes() -> None:
    html = _card("मिर्च (लाल मिर्च)").encode("utf-8")
    assert _title(html) == "मिर्च (लाल मिर्च)"


# --- genuine in-scope item still tags from the title --------------------- #


def test_cyber_security_title_tags_from_title() -> None:
    title = _title(_card("Cyber Security Audit and SOC Services"))
    result = Classifier().classify(title=title)
    assert "Cybersecurity" in result.title_tag_values


def test_ai_ml_title_tags_from_title() -> None:
    title = _title(_card("Selection of Agency for AI/ML Analytics Platform"))
    result = Classifier().classify(title=title)
    assert "AI/ML" in result.title_tag_values


# --- bid-document fallback ----------------------------------------------- #


def test_document_fallback_when_title_clipped_and_no_attribute() -> None:
    # Visible text is clipped and there is NO attribute holding the full string.
    html = _card("Retiblue Trypan blue 0 point 1...")
    doc = (
        "GeM Bid Document\n"
        "Ministry: Health\n"
        "BOQ Title: Retiblue Trypan Blue 0.1% Ophthalmic Solution\n"
        "Quantity: 500\n"
    )
    title = _title(html, resolver=lambda _tid: doc)
    assert title == "Retiblue Trypan Blue 0.1% Ophthalmic Solution"


def test_document_fallback_on_mojibaked_title() -> None:
    html = _card("Chili (??? ?????)")
    doc = "Item Category: Chili (Red Chilli Powder)\n"
    assert _title(html, resolver=lambda _tid: doc) == "Chili (Red Chilli Powder)"


def test_no_fallback_when_html_title_is_complete() -> None:
    # Resolver must NOT be consulted when the HTML already has a good title.
    called = {"n": 0}

    def resolver(_tid: str) -> str:
        called["n"] += 1
        return "should not be used"

    title = _title(_card("Cyber Security Audit and SOC Services"), resolver=resolver)
    assert title == "Cyber Security Audit and SOC Services"
    assert called["n"] == 0


# --- item-field extraction helper ---------------------------------------- #


def test_extract_gem_item_field_variants() -> None:
    assert (
        extract_gem_item_field("BOQ Title: Managed Cloud Services\nQuantity: 2")
        == "Managed Cloud Services"
    )
    # Bare label on its own line → value on the next line.
    assert extract_gem_item_field("Items:\nAngle Grinder Machine\n") == (
        "Angle Grinder Machine"
    )
    assert extract_gem_item_field("no relevant labels here") == ""
