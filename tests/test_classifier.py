"""Tests for the rule-based domain classifier."""

from __future__ import annotations

from app.qualification.taxonomy import ExcludedCategory, Tag
from app.services.classifier import Classifier

clf = Classifier()


def test_tags_core_domains() -> None:
    result = clf.classify(
        title="Selection of PMU consultant for AI/ML and Digital Transformation",
        department="Dept of IT",
        organisation="MeitY",
    )
    assert Tag.PMU in result.tags
    assert Tag.AI_ML in result.tags
    assert Tag.DIGITAL_TRANSFORMATION in result.tags
    assert Tag.CONSULTING in result.tags
    assert result.has_inscope_tag
    assert result.has_strong_inscope_tag


def test_genai_detected() -> None:
    result = clf.classify(title="Development of a GenAI based chatbot using LLM")
    assert Tag.GENAI in result.tags


def test_excluded_civil_works() -> None:
    result = clf.classify(title="Construction of boundary wall and road widening")
    assert ExcludedCategory.CIVIL_WORKS in result.excluded_categories
    assert not result.has_inscope_tag


def test_excluded_hardware_only() -> None:
    result = clf.classify(title="Supply of laptop and desktop computers")
    assert ExcludedCategory.HARDWARE_ONLY in result.excluded_categories


def test_software_platform_not_hardware_only() -> None:
    # "supply and installation of" was too generic and wrongly excluded
    # IT/system-integration bids; an integrated software platform must NOT be
    # flagged hardware_only and SHOULD earn an in-scope tag.
    result = clf.classify(
        title=(
            "Supply, installation and commissioning of "
            "an integrated software platform"
        )
    )
    assert ExcludedCategory.HARDWARE_ONLY not in result.excluded_categories
    assert result.has_inscope_tag
    assert Tag.APP_PLATFORM in result.tags or Tag.DIGITAL_TRANSFORMATION in result.tags


def test_no_tags_for_out_of_scope() -> None:
    result = clf.classify(title="Annual maintenance of garden lawns")
    assert result.tags == []
    assert not result.has_inscope_tag


def test_tags_are_sorted_and_stable() -> None:
    a = clf.classify(title="cloud and data analytics and cybersecurity platform")
    b = clf.classify(title="cybersecurity and cloud and data analytics platform")
    assert a.tag_values == b.tag_values  # deterministic ordering
