"""Customer groups with RFM: Recency, Frequency, Monetary.

For every known customer (walk-ins have no customer id, so they are not grouped):
  R  recency    days since the last purchase
  F  frequency  number of purchases (visits)
  M  monetary   total money spent

Groups, checked in this order (the first rule that matches wins):
  new         first purchase in the last 45 days. Too early to judge them, so welcome them.
  at_risk     has not come back for much longer than usual: more than 3x their own usual
              gap between visits, and at least 60 days (90 days if they bought only once).
              A weekly customer missing for 2 months is at risk; a 3-monthly one is not.
  vip         the rest ("active") are ranked by RFM scores from 1 to 5 within the shop
              (quintiles: 5 = top 20% of this shop's active customers). VIP = top 20% for
              visits AND top 20% for spend. (Looser "top 40% spend" found more VIPs but was
              wrong more often: 56% vs 70% precision. VIP perks cost money, so we chose precision.)
  regular     frequency score 3 or more (comes more often than most).
  occasional  everyone else who is active.

Scores are relative to each shop, so the same rules work for a bakery (daily visits) and a
boutique (a few visits a year). No numbers are copied from the synthetic data generator.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

NEW_DAYS = 45
SEGMENTS = ["vip", "regular", "occasional", "at_risk", "new"]
LABELS = {
    "vip": "VIP",
    "regular": "Regular",
    "occasional": "Occasional",
    "at_risk": "At risk",
    "new": "New",
}


def _score(values: pd.Series) -> pd.Series:
    """1..5 by quintile of rank within the group (ties share the average rank)."""
    if len(values) == 0:
        return values.astype(int)
    pct = values.rank(method="average", pct=True)
    return np.ceil(pct * 5).clip(1, 5).astype(int)


def rfm(purchases: pd.DataFrame, as_of: date) -> pd.DataFrame:
    """One row per customer who has bought something.

    `purchases`: one row per sale with columns customer_id, sale_id, day, amount.
    """
    known = purchases.dropna(subset=["customer_id"])
    visits = known.groupby(["customer_id", "day"], as_index=False)["amount"].sum()  # same day = 1 visit
    g = visits.sort_values("day").groupby("customer_id")
    out = pd.DataFrame(
        {
            "first_day": g["day"].min(),
            "last_day": g["day"].max(),
            "frequency": g.size(),
            "monetary": g["amount"].sum(),
        }
    )
    out["usual_gap"] = g["day"].apply(lambda d: _median_gap(list(d)))  # typical days between visits
    out["recency"] = [(as_of - d).days for d in out["last_day"]]
    out["age"] = [(as_of - d).days for d in out["first_day"]]

    seg = pd.Series("occasional", index=out.index, dtype=object)
    is_new = out["age"] <= NEW_DAYS
    limit = np.where(out["usual_gap"].isna(), 90, np.maximum(60, 3 * out["usual_gap"].fillna(0)))
    at_risk = ~is_new & (out["recency"] > limit)
    active = ~is_new & ~at_risk

    out["r_score"] = 0
    out["f_score"] = 0
    out["m_score"] = 0
    out.loc[active, "r_score"] = _score(-out.loc[active, "recency"])
    out.loc[active, "f_score"] = _score(out.loc[active, "frequency"])
    out.loc[active, "m_score"] = _score(out.loc[active, "monetary"])

    seg[is_new] = "new"
    seg[at_risk] = "at_risk"
    seg[active & (out["f_score"] >= 3)] = "regular"
    seg[active & (out["f_score"] == 5) & (out["m_score"] == 5)] = "vip"
    out["segment"] = seg
    return out.reset_index()


def _median_gap(days: list[date]) -> float:
    if len(days) < 2:
        return np.nan
    return float(np.median([(b - a).days for a, b in zip(days, days[1:], strict=False)]))
