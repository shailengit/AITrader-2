"""Edge reviewer (8 deterministic criteria) and residual-edge attribution."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import numpy as np
import pandas as pd
import pytest

from app.services.edge.residual import residual_edge
from app.services.edge.reviewer import CRITERIA, review


def draft(**overrides):
    base = {
        "hypothesis": "Names making a 20-day high on volume keep outperforming for 10 days.",
        "lookahead_safe": True,
        "data_ready": True,
        "entry_rule": "Buy at the next open after the signal.",
        "exit_rule": "Exit on a close below the 20-day MA or after 10 sessions.",
        "stop_loss": 0.08,
        "sizing": "Equal weight across at most five names.",
        "cost_bps": 5.0,
        "capacity_note": "S&P 1500, median dollar volume above $20M.",
        "oos_plan": "Hold out the last 18 months; no tuning on the holdout.",
    }
    base.update(overrides)
    return base


def test_a_complete_draft_passes_every_criterion():
    result = review(draft())
    assert result["verdict"] == "PASS"
    assert result["score"] == pytest.approx(100.0)
    assert len(result["checks"]) == len(CRITERIA)
    assert all(check["passed"] for check in result["checks"].values())


def test_a_missing_stop_is_a_reject_not_a_revise():
    result = review(draft(stop_loss=None))
    assert result["verdict"] == "REJECT"
    assert "risk" in result["failed"]


def test_undeclared_lookahead_safety_is_a_reject():
    result = review(draft(lookahead_safe=False))
    assert result["verdict"] == "REJECT"
    assert "lookahead" in result["failed"]


def test_a_vague_but_safe_draft_needs_revision():
    result = review(draft(cost_bps=None, capacity_note="", oos_plan=""))
    assert result["verdict"] == "REVISE"
    assert set(result["failed"]) == {"costs", "capacity", "oos"}


def test_the_score_is_weighted_by_criterion():
    result = review(draft(oos_plan=""))
    total = sum(spec.weight for spec in CRITERIA.values())
    remaining = total - CRITERIA["oos"].weight
    assert result["score"] == pytest.approx(round(100 * remaining / total, 2))


def test_an_empty_draft_is_rejected():
    assert review({})["verdict"] == "REJECT"


# ---------------------------------------------------------------------------
# Residual edge
# ---------------------------------------------------------------------------

def test_a_constant_edge_shows_up_as_alpha():
    rng = np.random.default_rng(3)
    factor = pd.Series(rng.normal(0, 0.01, 300), name="factor")
    returns = pd.Series(0.001 + rng.normal(0, 0.0005, 300), name="ret")
    result = residual_edge(returns, factor.to_frame())
    assert result["alpha"] == pytest.approx(0.001, abs=2e-4)
    assert result["alpha_t"] > 10
    assert result["r2"] < 0.1


def test_returns_explained_by_the_factor_have_no_alpha():
    rng = np.random.default_rng(5)
    factor = pd.Series(rng.normal(0, 0.01, 300), name="factor")
    returns = factor * 1.0 + pd.Series(rng.normal(0, 0.0001, 300), name="ret")
    result = residual_edge(returns, factor.to_frame())
    assert abs(result["alpha"]) < 1e-3
    assert result["r2"] > 0.9


def test_too_little_data_is_reported_not_guessed():
    result = residual_edge(pd.Series([0.01, 0.02]), pd.DataFrame({"f": [1.0, 2.0]}))
    assert result["error"]


def test_a_hypothesis_becomes_an_honest_draft_with_open_questions():
    from app.services.edge.pipeline import draft_from_hypothesis

    draft = draft_from_hypothesis(
        {"why": "Sector leaders keep leading", "source": "sectors", "ticker": "XLK"}
    )
    assert draft["hypothesis"] == "Sector leaders keep leading"
    assert draft["data_ready"] is True
    assert draft["lookahead_safe"] is False     # must be declared, not assumed
    assert draft["entry_rule"] == ""
    result = review(draft)
    assert result["verdict"] == "REJECT"
    assert "lookahead" in result["failed"]
