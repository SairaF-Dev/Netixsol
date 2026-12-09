"""Demand forecasting: how many of each product will sell on each of the next 28 days.

Two models, so we can prove the clever one is worth it:

  seasonal naive   "the next week looks like the last week" (repeat the last 7 days).
                   No learning at all. Any real model must beat this.
  LightGBM         a gradient-boosted tree model trained on the shop's own history. It sees
                   recent sales levels AND the Pakistani calendar (days until Eid, Ramadan,
                   sale days), so it can predict a rush the last week never showed.

How LightGBM is trained ("direct" multi-horizon forecasting)
-------------------------------------------------------------
Pretend we stand on day `o` (the origin, "today") and want the sales of day `t = o + h`
(h = 1..28 days ahead). Everything the model sees must be known on day `o`:
  lvl7, lvl28   average daily sales in the last 7 / 28 days before o
  dow4          average of the last 4 same-weekday days known on o
  ev_share7     how many of the last 7 days were event days (so a spike is not taken as normal)
  age           days since the product first sold (new products have little history)
  h, dow        how far ahead, and the weekday of t
  to_fitr, to_adha, in_eid, in_ramadan, in_sale   the calendar on day t (known in advance)
  category, price
Training rows are every (o, h) pair in the past; the target is what really sold on t.
One model per shop: shops never share data (tenant isolation applies to models too).

Error measure: WAPE = sum |actual - forecast| / sum actual. 0.30 means "off by 30% of the
units sold". It works with the many zero days that small shops have (MAPE would divide by 0).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import lightgbm as lgb
import numpy as np
import pandas as pd

from app.pk_calendar import EVENTS, days_until

HORIZON = 28  # days ahead we forecast
MIN_HISTORY = 28  # days of history needed before a day can be an origin
LEAD_TIME = 7  # days from ordering to the goods arriving (assumed, typical local supplier)
REVIEW_DAYS = 7  # the owner checks the reorder list once a week
SERVICE_Z = 1.65  # safety stock for ~95% chance of not running out during the lead time
SALE_EVENTS = ("sale_11_11", "white_friday", "independence_day")

FEATURES = [
    "h",
    "dow",
    "to_fitr",
    "to_adha",
    "in_eid",
    "in_ramadan",
    "in_sale",
    "lvl7",
    "lvl28",
    "dow4",
    "ev_share7",
    "age",
    "price",
    "category",
]


# ---------------------------------------------------------------- calendar
def calendar_features(days: list[date]) -> pd.DataFrame:
    """One row per day: the event features the model uses (all known in advance)."""
    rows = []
    for d in days:
        to_fitr, to_adha = days_until("eid_ul_fitr", d), days_until("eid_ul_adha", d)
        rows.append(
            {
                "dow": d.weekday(),
                # days until each Eid, 0 = not in the next 14 days. Two separate features: the two
                # Eids change sales very differently (Fitr = new clothes, a 4x boutique rush; Adha
                # is smaller). One shared "Eid" feature made the model expect a Fitr-size rush
                # before Adha (+63% too high in the boutique backtest); separate features fixed it.
                "to_fitr": to_fitr if 1 <= to_fitr <= 14 else 0,
                "to_adha": to_adha if 1 <= to_adha <= 14 else 0,
                "in_eid": int(EVENTS["eid_ul_fitr"].covers(d) or EVENTS["eid_ul_adha"].covers(d)),
                "in_ramadan": int(EVENTS["ramadan"].covers(d)),
                "in_sale": int(any(EVENTS[k].covers(d) for k in SALE_EVENTS)),
            }
        )
    cal = pd.DataFrame(rows)
    cal["event"] = ((cal.to_fitr + cal.to_adha > 0) | (cal.in_eid + cal.in_ramadan + cal.in_sale > 0)).astype(
        int
    )
    return cal


# ---------------------------------------------------------------- data
@dataclass
class History:
    """Daily units sold: Y[p, d] = units of product p sold on day d (0 if none)."""

    products: pd.DataFrame  # one row per product: id, sku, name, category, price, stock_qty
    days: list[date]
    Y: np.ndarray

    @classmethod
    def build(cls, products: pd.DataFrame, lines: pd.DataFrame, start: date, end: date) -> History:
        """`lines`: columns day, product_id, qty (one row per sale line or pre-summed)."""
        days = [start + timedelta(n) for n in range((end - start).days + 1)]
        products = products.reset_index(drop=True)
        row_of = {pid: i for i, pid in enumerate(products["id"])}
        Y = np.zeros((len(products), len(days)))
        if len(lines):
            p = lines["product_id"].map(row_of)
            d = lines["day"].map(lambda x: (x - start).days)
            keep = p.notna() & (d >= 0) & (d < len(days))
            np.add.at(Y, (p[keep].astype(int).to_numpy(), d[keep].astype(int).to_numpy()), lines["qty"][keep])
        return cls(products, days, Y)

    def until(self, last: int) -> History:
        """The history as it looked on day index `last` (later days removed): for backtests."""
        return History(self.products, self.days[: last + 1], self.Y[:, : last + 1])


def _window_mean(C: np.ndarray, end: np.ndarray, length: int) -> np.ndarray:
    """Mean of Y over days [end-length+1, end] from cumulative sums C (C[:, i] = sum of days < i)."""
    start = np.maximum(end - length + 1, 0)
    return (C[:, end + 1] - C[:, start]) / (end + 1 - start)


def _rows(hist: History, cal: pd.DataFrame, origins: np.ndarray, h: int) -> pd.DataFrame:
    """Feature rows for every product, for each origin o in `origins`, predicting day o + h."""
    Y = hist.Y
    n_p = Y.shape[0]
    C = np.concatenate([np.zeros((n_p, 1)), Y.cumsum(axis=1)], axis=1)
    ev = np.concatenate([[0], cal["event"].to_numpy().cumsum()])
    first_sale = np.where(Y.sum(axis=1) > 0, (Y > 0).argmax(axis=1), 10**6)

    t = origins + h
    k0 = 7 * math.ceil(h / 7)  # nearest same-weekday day that is known on the origin
    same_dow = [t - k0 - 7 * j for j in range(4)]
    dow4 = np.mean([Y[:, np.maximum(s, 0)] for s in same_dow], axis=0)

    frame = {
        "p": np.repeat(np.arange(n_p), len(origins)),
        "o": np.tile(origins, n_p),
        "h": h,
        "lvl7": _window_mean(C, origins, 7).ravel(),
        "lvl28": _window_mean(C, origins, 28).ravel(),
        "dow4": dow4.ravel(),
        "ev_share7": np.tile((ev[origins + 1] - ev[np.maximum(origins - 6, 0)]) / 7, n_p),
        "age": np.clip(origins[None, :] - first_sale[:, None], -1, 365).ravel(),
    }
    df = pd.DataFrame(frame)
    df["t"] = df["o"] + h
    calendar = cal.iloc[df["t"]].reset_index(drop=True)
    for col in ("dow", "to_fitr", "to_adha", "in_eid", "in_ramadan", "in_sale"):
        df[col] = calendar[col].to_numpy()
    df["price"] = hist.products["price"].astype(float).to_numpy()[df["p"]]
    df["category"] = pd.Categorical(
        hist.products["category"].to_numpy()[df["p"]], categories=sorted(hist.products["category"].unique())
    )
    if (df["t"] < Y.shape[1]).all():
        df["y"] = Y[df["p"], df["t"]]
    return df


# ---------------------------------------------------------------- models
def seasonal_naive(hist: History, horizon: int = HORIZON) -> np.ndarray:
    """Repeat the last 7 days. Shape (products, horizon)."""
    last_week = hist.Y[:, -7:]
    return np.stack([last_week[:, (h - 1) % 7] for h in range(1, horizon + 1)], axis=1)


LGBM_PARAMS = {
    "objective": "poisson",  # counts of units: never negative, many zeros
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_data_in_leaf": 40,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "feature_fraction": 0.9,
    "seed": 0,
    "num_threads": 4,
    "verbose": -1,
}
N_TREES = 300


def _fit(train: pd.DataFrame) -> lgb.Booster:
    data = lgb.Dataset(train[FEATURES], train["y"], categorical_feature=["category"])
    return lgb.train(LGBM_PARAMS, data, num_boost_round=N_TREES)


def lightgbm_forecast(hist: History, horizon: int = HORIZON) -> np.ndarray:
    """Train on this shop's past, then forecast the next `horizon` days. Shape (products, horizon).

    With too little history to train on, falls back to the seasonal naive forecast.
    """
    n_days = hist.Y.shape[1]
    future = [hist.days[-1] + timedelta(n) for n in range(1, horizon + 1)]
    cal = calendar_features(hist.days + future)
    train = []
    for h in range(1, horizon + 1):
        origins = np.arange(MIN_HISTORY - 1, n_days - h)
        if len(origins):
            train.append(_rows(hist, cal, origins, h))
    if not train or sum(len(t) for t in train) < 500 or hist.Y.sum() == 0:
        return seasonal_naive(hist, horizon)
    train_df = pd.concat(train, ignore_index=True)
    model = _fit(train_df)

    out = np.zeros((hist.Y.shape[0], horizon))
    origin = np.array([n_days - 1])
    for h in range(1, horizon + 1):
        # the target day is in the future, so the row has no "y"; _rows only needs the calendar for it
        rows = _rows(_padded(hist, horizon), cal, origin, h)
        out[:, h - 1] = model.predict(rows[FEATURES])
    return out


def _padded(hist: History, horizon: int) -> History:
    """History with `horizon` empty future days added, so feature code can index them (never read as y)."""
    pad = np.zeros((hist.Y.shape[0], horizon))
    future = [hist.days[-1] + timedelta(n) for n in range(1, horizon + 1)]
    return History(hist.products, hist.days + future, np.concatenate([hist.Y, pad], axis=1))


# ---------------------------------------------------------------- evaluation
def wape(actual: np.ndarray, forecast: np.ndarray) -> float:
    total = float(np.sum(actual))
    return float(np.sum(np.abs(actual - forecast)) / total) if total else float("nan")


def weekly(a: np.ndarray) -> np.ndarray:
    """Sum days into weeks per product (the owner reorders weekly, so weekly error matters most)."""
    weeks = a.shape[1] // 7
    return a[:, : weeks * 7].reshape(a.shape[0], weeks, 7).sum(axis=2)


@dataclass
class Score:
    daily: float  # WAPE per product per day
    weekly: float  # WAPE per product per week
    bias: float  # sum forecast / sum actual (1.0 = right on average, 1.2 = 20% too high)
    event_days: float  # daily WAPE only on Eid / Ramadan / sale days in the window


@dataclass
class Backtest:
    cutoff: date
    units: float
    event_days: int
    naive: Score
    lgbm: Score


def _score(actual: np.ndarray, forecast: np.ndarray, event: np.ndarray) -> Score:
    return Score(
        daily=wape(actual, forecast),
        weekly=wape(weekly(actual), weekly(forecast)),
        bias=float(forecast.sum() / actual.sum()) if actual.sum() else float("nan"),
        event_days=wape(actual[:, event], forecast[:, event]) if event.any() else float("nan"),
    )


def backtest(hist: History, cutoff: date, horizon: int = HORIZON) -> Backtest:
    """Train on days up to `cutoff`, forecast the next `horizon` days, compare with what really sold."""
    c = hist.days.index(cutoff)
    past = hist.until(c)
    actual = hist.Y[:, c + 1 : c + 1 + horizon]
    event = calendar_features(hist.days[c + 1 : c + 1 + horizon])["event"].to_numpy().astype(bool)
    return Backtest(
        cutoff=cutoff,
        units=float(actual.sum()),
        event_days=int(event.sum()),
        naive=_score(actual, seasonal_naive(past, horizon), event),
        lgbm=_score(actual, lightgbm_forecast(past, horizon), event),
    )


# ---------------------------------------------------------------- stock decisions
def stock_plan(hist: History, forecast: np.ndarray) -> pd.DataFrame:
    """What to reorder, and which stock is low, dead or too much. One row per product.

    reorder point   = expected sales during the lead time + safety stock
    safety stock    = z * (day-to-day spread of sales) * sqrt(lead time)
    status          out (0 in stock), low (at or below the reorder point), dead (stock but at most 1
                    sale in 60 days), overstock (more than 90 days of expected sales), ok
    suggested order = enough for lead time + one week + safety stock, minus what is on the shelf
    """
    recent = hist.Y[:, -28:]
    sigma = recent.std(axis=1)
    per_day = forecast[:, :HORIZON].mean(axis=1)
    lead_demand = forecast[:, :LEAD_TIME].sum(axis=1)
    safety = SERVICE_Z * sigma * math.sqrt(LEAD_TIME)
    reorder_point = np.ceil(lead_demand + safety)
    need = forecast[:, : LEAD_TIME + REVIEW_DAYS].sum(axis=1) + safety
    sold_60 = hist.Y[:, -60:].sum(axis=1)

    plan = hist.products[["id", "sku", "name", "category", "stock_qty"]].copy()
    plan["forecast_7d"] = forecast[:, :7].sum(axis=1).round(1)
    plan["forecast_28d"] = forecast[:, :HORIZON].sum(axis=1).round(1)
    plan["reorder_point"] = reorder_point.astype(int)
    stock = plan["stock_qty"].to_numpy()
    cover = np.where(per_day > 0, stock / np.maximum(per_day, 1e-9), np.inf)
    status = np.full(len(plan), "ok", dtype=object)
    status[cover > 90] = "overstock"
    status[(stock > 0) & (sold_60 <= 1)] = "dead"
    status[(stock <= reorder_point) & (per_day > 0.05)] = "low"
    status[(stock <= 0) & (per_day > 0.05)] = "out"
    plan["status"] = status
    plan["days_of_cover"] = np.where(np.isfinite(cover), np.round(cover, 1), None)
    order = np.ceil(np.maximum(need - stock, 0))
    plan["suggested_order"] = np.where(np.isin(status, ["low", "out"]), order, 0).astype(int)
    return plan
