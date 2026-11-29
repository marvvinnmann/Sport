"""Historical evidence for strategies and markets, read from the committed research tables in reports/.

The app shows a strategy's status honestly:
    historically_validated  ≥ 300 out-of-sample bets and closing line value significantly above zero
    under_evaluation        too few bets, or results not distinguishable from zero
    underperforming         closing line value or yield significantly below zero
    untested                no historical data for this strategy
Prospective (forward) paper-trading results are added on top (see ``prospective_status``).
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd

from sportpred.config import PROJECT_ROOT

STATUS_LABEL = {"historically_validated": "Historically validated", "under_evaluation": "Under evaluation",
                "underperforming": "Underperforming", "untested": "Untested",
                "paper_performing": "Performing well in paper trading", "paper_underperforming": "Underperforming in paper trading"}


@lru_cache(maxsize=1)
def strategy_table() -> pd.DataFrame:
    p = PROJECT_ROOT / "reports" / "strategy_evidence.csv"
    if not p.exists():
        return pd.DataFrame()
    return pd.read_csv(p)


def strategy_evidence(key: str) -> dict | None:
    t = strategy_table()
    if t.empty or key not in set(t["strategy"]):
        return None
    r = t[t["strategy"] == key].iloc[0].to_dict()
    r = {k: (None if isinstance(v, float) and pd.isna(v) else v) for k, v in r.items()}
    r["status_label"] = STATUS_LABEL.get(r["status"], r["status"])
    return r


def evidence_for(model: str | None, market: str, odds: float | None) -> dict | None:
    """Which strategy's historical record applies to a single selection."""
    if model == "market":
        if market == "OU25":
            return strategy_evidence("value_singles_ou25")
        if odds is not None and odds <= 2.5:
            return strategy_evidence("low_variance_singles") or strategy_evidence("value_singles_1x2")
        return strategy_evidence("value_singles_1x2")
    if model in ("dixon_coles", "elo"):
        return strategy_evidence("model_only_value")
    return None


def prospective_status(settled: int, avg_clv: float | None, min_bets: int = 100) -> str:
    if settled < min_bets or avg_clv is None:
        return "under_evaluation"
    return "paper_performing" if avg_clv > 0 else "paper_underperforming"
