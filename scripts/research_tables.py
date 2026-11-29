"""Reproduce the pooled backtest, CLV-by-season and anchor-comparison tables used in docs/RESEARCH.md.

Run after `sportpred evaluate`:   python scripts/research_tables.py
Writes reports/pooled_backtests.csv, reports/clv_by_season.csv, reports/anchor_comparison.csv
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
warnings.filterwarnings("ignore")

from sportpred.betting.odds import devig  # noqa: E402
from sportpred.config import StakingSettings  # noqa: E402
from sportpred.data.repository import best_price  # noqa: E402
from sportpred.evaluation.backtest import BacktestConfig, run_backtest  # noqa: E402
from sportpred.services.evaluation import available_walk_forward_models, load_walk_forward  # noqa: E402

OUT = ROOT / "reports"
FLAT = StakingSettings(method="flat")


def pooled() -> pd.DataFrame:
    rows = []
    for model in available_walk_forward_models():
        df = load_walk_forward(model)
        for market in ("1X2", "OU25"):
            if market == "OU25" and ("p_OVER" not in df or df["p_OVER"].isna().all()):
                continue
            for src in ("market_avg", "pinnacle", "bet365", "best_book", "market_max"):
                for ev in (0.02, 0.03, 0.04):
                    _, s = run_backtest(df, BacktestConfig(market=market, price_source=src, min_ev=ev, staking=FLAT))
                    rows.append({"model": model, "market": market, "price_source": src, "min_ev": ev,
                                 "bets": s.get("n_bets", 0), "flat_yield": s.get("flat_yield"),
                                 "yield_ci_low": s.get("flat_yield_ci_low"), "yield_ci_high": s.get("flat_yield_ci_high"),
                                 "avg_clv": s.get("avg_clv"), "clv_ci_low": s.get("avg_clv_ci_low"),
                                 "clv_ci_high": s.get("avg_clv_ci_high"), "share_beat_close": s.get("share_positive_clv"),
                                 "avg_odds": s.get("avg_odds")})
        print("pooled:", model)
    return pd.DataFrame(rows)


def by_season() -> pd.DataFrame:
    rows = []
    for model in [m for m in ("market", "blend", "ensemble") if m in available_walk_forward_models()]:
        df = load_walk_forward(model)
        for market in ("1X2", "OU25"):
            for season, g in df.groupby("season"):
                _, s = run_backtest(g, BacktestConfig(market=market, price_source="best_book", min_ev=0.03, staking=FLAT))
                rows.append({"model": model, "market": market, "season": season, "bets": s.get("n_bets", 0),
                             "flat_yield": s.get("flat_yield"), "yield_ci_low": s.get("flat_yield_ci_low"),
                             "yield_ci_high": s.get("flat_yield_ci_high"), "avg_clv": s.get("avg_clv"),
                             "clv_ci_low": s.get("avg_clv_ci_low"), "clv_ci_high": s.get("avg_clv_ci_high"),
                             "closing_reference": g["ref_close_source_1X2"].mode().iloc[0],
                             "anchor": g["ref_pre_source_1X2"].mode().iloc[0]})
    return pd.DataFrame(rows)


def anchors() -> pd.DataFrame:
    """Which pre-closing price is the best anchor? Bet best-book prices with EV >= 3% vs each anchor."""
    d0 = load_walk_forward("market")
    rows = []
    eras = {"2019-2025 (Pinnacle available)": ["1920", "2021", "2122", "2223", "2324", "2425"],
            "2025-2027 (Pinnacle gone)": ["2526", "2627"]}
    for era, seasons in eras.items():
        d = d0[d0["season"].isin(seasons)]
        close = d[["ref_close_H", "ref_close_D", "ref_close_A"]].to_numpy(float)
        prices = [best_price(d, s)[0].to_numpy(float) for s in "HDA"]
        for name, method in (("pinnacle", "power"), ("market_avg", "power"), ("betfair_exchange", "multiplicative")):
            cols = [f"{name}_{s}" for s in "HDA"]
            if not all(c in d for c in cols):
                continue
            ok = d[cols].notna().all(axis=1).to_numpy()
            P = np.full((len(d), 3), np.nan)
            P[ok] = np.column_stack(devig([d.loc[ok, c].to_numpy(float) for c in cols], method=method))
            clv = []
            for i in range(3):
                ev = P[:, i] * prices[i] - 1
                c = prices[i] * close[:, i] - 1
                m = (ev >= 0.03) & (prices[i] >= 1.5) & (prices[i] <= 5) & np.isfinite(c)
                clv.append(c[m])
            c = np.concatenate(clv)
            if len(c):
                rows.append({"era": era, "anchor": name, "bets": len(c), "avg_clv": c.mean(),
                             "std_error": c.std(ddof=1) / np.sqrt(len(c))})
    return pd.DataFrame(rows)


MOVE_BAND = {"H": 0.020, "D": 0.009, "A": 0.017, "O": 0.018, "U": 0.018}  # = services.predictions.MARKET_MOVE_BAND


def _live_rule_bets(market: str, max_odds: float = 5.0) -> pd.DataFrame:
    """Out-of-sample bets selected exactly like the live 'market' model: EV >= 3% at the best named
    bookmaker, odds 1.5–max_odds, EV still > 0 at the low end of the price-move band; one per match."""
    from sportpred.evaluation.backtest import candidate_bets

    d = load_walk_forward("market")
    cfg = BacktestConfig(market=market, price_source="best_book", min_ev=0.03, max_odds=max_odds, staking=FLAT)
    c = candidate_bets(d, cfg).dropna(subset=["prob", "odds"])
    band = c["selection"].map(MOVE_BAND)
    ok = (c["ev"] >= 0.03) & (c["edge"] >= 0.01) & (c["odds"] >= 1.5) & (c["odds"] <= max_odds) \
        & ((c["prob"] - band) * c["odds"] > 1)
    c = c[ok].sort_values("ev", ascending=False).drop_duplicates("match_id")
    return c.sort_values(["date", "match_id"])


def _summary(name: str, pnl: np.ndarray, clv: np.ndarray, won: np.ndarray, odds: np.ndarray, dates: np.ndarray,
             note: str) -> dict:
    from sportpred.evaluation.metrics import bootstrap_mean_ci

    y, ylo, yhi = bootstrap_mean_ci(pnl, block=dates)
    ok = np.isfinite(clv)
    c, clo, chi = bootstrap_mean_ci(clv[ok]) if ok.any() else (np.nan,) * 3
    if len(pnl) < 300:
        status = "under_evaluation"
    elif clo > 0:
        status = "historically_validated"
    elif chi < 0 or yhi < 0:
        status = "underperforming"
    else:
        status = "under_evaluation"
    return {"strategy": name, "bets": len(pnl), "hit_rate": float(np.mean(won)) if len(won) else None,
            "avg_odds": float(np.mean(odds)) if len(odds) else None, "flat_yield": y, "yield_ci_low": ylo,
            "yield_ci_high": yhi, "avg_clv": c, "clv_ci_low": clo, "clv_ci_high": chi, "status": status,
            "period": "2019-07 to 2026-11 (out-of-sample)", "note": note}


def strategy_evidence() -> pd.DataFrame:
    rows = []
    for name, market, max_odds, note in (
        ("value_singles_1x2", "1X2", 5.0, "market-consensus value singles, match result, live selection rule"),
        ("low_variance_singles", "1X2", 2.5, "same rule restricted to odds <= 2.50 (fewer long losing runs)"),
        ("value_singles_ou25", "OU25", 5.0, "market-consensus value singles, over/under 2.5 goals"),
    ):
        b = _live_rule_bets(market, max_odds)
        pnl = np.where(b["won"], b["odds"] - 1, -1.0)
        rows.append(_summary(name, pnl, b["clv"].to_numpy(float), b["won"].to_numpy(), b["odds"].to_numpy(),
                             b["date"].to_numpy(), note))
    # doubles: pair same-day value singles from different matches (highest EV first)
    b = _live_rule_bets("1X2")
    pairs = []
    for _, g in b.groupby("date"):
        g = g.sort_values("ev", ascending=False)
        for i in range(0, len(g) - 1, 2):
            a, c = g.iloc[i], g.iloc[i + 1]
            pairs.append({"date": a["date"], "odds": a["odds"] * c["odds"], "won": bool(a["won"] and c["won"]),
                          "clv": (1 + a["clv"]) * (1 + c["clv"]) - 1})
    p = pd.DataFrame(pairs)
    if not p.empty:
        rows.append(_summary("value_doubles", np.where(p["won"], p["odds"] - 1, -1.0), p["clv"].to_numpy(float),
                             p["won"].to_numpy(), p["odds"].to_numpy(), p["date"].to_numpy(),
                             "two value singles from different matches on the same day, combined"))
    # the contrast case: betting a standalone model's own "value"
    dc = load_walk_forward("dixon_coles")
    bb, s = run_backtest(dc, BacktestConfig(market="1X2", price_source="best_book", min_ev=0.03, staking=FLAT))
    rows.append(_summary("model_only_value", np.where(bb["won"], bb["odds"] - 1, -1.0), bb["clv"].to_numpy(float),
                         bb["won"].to_numpy(), bb["odds"].to_numpy(), bb["date"].to_numpy(),
                         "Dixon-Coles probabilities alone (no market anchor)"))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    pooled().to_csv(OUT / "pooled_backtests.csv", index=False)
    by_season().to_csv(OUT / "clv_by_season.csv", index=False)
    anchors().to_csv(OUT / "anchor_comparison.csv", index=False)
    strategy_evidence().to_csv(OUT / "strategy_evidence.csv", index=False)
    print("wrote reports/pooled_backtests.csv, clv_by_season.csv, anchor_comparison.csv, strategy_evidence.csv")
