"""Check retrospective associations after adjusting for population age."""

import copy
import csv
import os
from pathlib import Path

import pytest
from tools.compare_soc_turnout import compare

PANEL = Path(os.environ.get("SOC_PANEL_CSV", "build/soc-real-panel.csv"))
AGE = Path(os.environ.get("SOC_AGE_CSV", "build/soc-age-standardised.csv"))

pytestmark = pytest.mark.skipif(
    not PANEL.is_file() or not AGE.is_file(),
    reason="Requires separately verified real 2023 Census/turnout panel artifacts",
)


def rows() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """Load a fresh copy of the age strata."""
    with PANEL.open() as f:
        panel = list(csv.DictReader(f))
    with AGE.open() as f:
        age = list(csv.DictReader(f))
    return panel, age


def test_65_general_7_maori_and_supported_comparisons() -> None:
    """Compare the 65 general and seven Māori electorates separately."""
    p, a = rows()
    out = compare(p, a)
    assert out["scope"] == "retrospective_geographic_descriptive_only"
    assert out["source_status"] == "source_derived_candidate_not_published"
    assert out["groups"]["general_electorate"]["n_areas"] == 65
    assert out["groups"]["maori_electorate"]["n_areas"] == 7
    assert (
        out["groups"]["general_electorate"]["comparisons"][
            "median_personal_income_nzd"
        ]["raw"]["n"]
        == 65
    )
    assert (
        out["groups"]["general_electorate"]["comparisons"][
            "median_personal_income_nzd"
        ]["national_age_adjusted"]["n"]
        == 65
    )
    assert (
        out["groups"]["general_electorate"]["comparisons"][
            "median_personal_income_nzd"
        ]["raw"]["pearson"]
        != out["groups"]["general_electorate"]["comparisons"][
            "median_personal_income_nzd"
        ]["national_age_adjusted"]["pearson"]
    )


def test_unpublished_and_noncausal_claims() -> None:
    """Keep the findings unpublished and the interpretation noncausal."""
    p, a = rows()
    out = compare(p, a)
    assert out["causal_inference"] is False
    assert out["p_values"] is None
    assert out["prognostic_prediction"] is False


def test_tampered_turnout_counts_rejected() -> None:
    """Reject altered turnout counts."""
    p, a = rows()
    q = copy.deepcopy(p)
    q[0]["enrolled"] = "10"
    with pytest.raises(ValueError, match="turnout"):
        compare(q, a)


def test_mismatched_election_vintage_rejected() -> None:
    """Reject incompatible election years."""
    p, a = rows()
    q = copy.deepcopy(p)
    q[0]["boundary_vintage"] = "2025"
    with pytest.raises(ValueError, match="boundary"):
        compare(q, a)


def test_suppressed_indicator_excluded_not_zero() -> None:
    """Exclude suppressed indicators from the calculation."""
    p, a = rows()
    q = copy.deepcopy(p)
    q[0]["median_personal_income_nzd"] = ""
    q[0]["indicator_status"] = "suppressed"
    res = compare(q, a)
    assert (
        res["groups"]["general_electorate"]["comparisons"][
            "median_personal_income_nzd"
        ]["raw"]["n"]
        == 64
    )


def test_no_false_population_merging() -> None:
    """Keep distinct population groups separate."""
    p, a = rows()
    q = copy.deepcopy(a)
    q[0]["geography_system"] = "maori_electorate"
    with pytest.raises(ValueError, match="electorate"):
        compare(p, q)
