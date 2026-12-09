"""Recommendations: "frequently bought together" and personal product suggestions.

Three signals, all learnt from the shop's own sales:

  bought together   products in the SAME sale (phone + cover, bread + eggs).
                    confidence(A -> B) = share of sales with A that also have B
                    lift(A, B)         = how much more often they go together than by chance
                                         (1 = chance, 3 = three times more often)
  similar taste     products bought by the SAME customers over time ("people who buy lawn suits
                    also buy chiffon dupattas"), as cosine similarity between product columns
                    of the customer x product matrix (item-based collaborative filtering).
  own history       what this customer buys again and again (bread every day, a favourite brand).

Baseline: popularity = the shop's best sellers of the last 30 days, the same list for everyone.
A personal method is only worth it if it beats this (measured as Precision@K in
tools/reco_eval.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

MIN_PAIR_SALES = 5  # a pair must appear in at least 5 sales to be shown as "bought together"
MIN_LIFT = 1.5
POPULAR_DAYS = 30  # "trending now": 30 days beat 90 in tests (shops are seasonal)

# blend weights of the hybrid (each signal is scaled to 0..1 per customer first)
W_OWN, W_TASTE, W_TOGETHER, W_POPULAR = 1.0, 1.0, 0.5, 0.2


@dataclass
class Recommender:
    product_ids: list
    customer_ids: list
    together: np.ndarray  # (P, P) number of sales containing both products
    n_sales: int
    item_sales: np.ndarray  # (P,) number of sales containing each product
    taste: np.ndarray  # (P, P) cosine similarity over customers
    owned: np.ndarray  # (C, P) units each customer bought
    popular: np.ndarray  # (P,) units in the last 90 days

    @classmethod
    def fit(cls, lines: pd.DataFrame, product_ids: list, as_of: date) -> Recommender:
        """`lines`: one row per sale line: sale_id, customer_id (None for walk-ins), day, product_id, qty."""
        col = {p: i for i, p in enumerate(product_ids)}
        lines = lines[lines["product_id"].isin(col)]
        p_idx = lines["product_id"].map(col).to_numpy()

        sale_codes, sale_idx = np.unique(lines["sale_id"].astype(str), return_inverse=True)
        basket = np.zeros((len(sale_codes), len(product_ids)))
        basket[sale_idx, p_idx] = 1
        together = basket.T @ basket

        known = lines["customer_id"].notna().to_numpy()
        customer_ids = sorted(set(lines.loc[known, "customer_id"]), key=str)
        row = {c: i for i, c in enumerate(customer_ids)}
        owned = np.zeros((len(customer_ids), len(product_ids)))
        np.add.at(
            owned, (lines.loc[known, "customer_id"].map(row).to_numpy(), p_idx[known]), lines["qty"][known]
        )

        bought = (owned > 0).astype(float)
        norms = np.linalg.norm(bought, axis=0)
        taste = (bought.T @ bought) / np.maximum(np.outer(norms, norms), 1e-9)
        np.fill_diagonal(taste, 0)

        recent = (lines["day"] > as_of - timedelta(POPULAR_DAYS)).to_numpy()
        popular = np.bincount(p_idx[recent], weights=lines["qty"][recent], minlength=len(product_ids))
        return cls(
            list(product_ids),
            customer_ids,
            together,
            len(sale_codes),
            np.diag(together).copy(),
            taste,
            owned,
            popular,
        )

    # ---------------- bought together
    def pairs(self, product: int) -> pd.DataFrame:
        """Products bought together with `product`, best first (index, sales, confidence, lift)."""
        n_a = self.item_sales[product]
        both = self.together[product].copy()
        both[product] = 0
        conf = both / max(n_a, 1)
        lift = both * self.n_sales / np.maximum(n_a * self.item_sales, 1)
        df = pd.DataFrame({"product": range(len(both)), "sales": both, "confidence": conf, "lift": lift})
        df = df[(df["sales"] >= MIN_PAIR_SALES) & (df["lift"] >= MIN_LIFT)]
        return df.sort_values(["confidence", "lift"], ascending=False)

    def _together_scores(self, history: np.ndarray) -> np.ndarray:
        conf = self.together / np.maximum(self.item_sales[:, None], 1)
        lift = self.together * self.n_sales / np.maximum(np.outer(self.item_sales, self.item_sales), 1)
        strong = np.where((lift >= MIN_LIFT) & (self.together >= MIN_PAIR_SALES), conf, 0)
        np.fill_diagonal(strong, 0)
        return (history > 0).astype(float) @ strong

    def complete_basket(self, basket: list[int], k: int = 5) -> list[int]:
        """What else to offer at the counter: bought-together first, best sellers fill the rest."""
        have = np.zeros(len(self.product_ids))
        have[basket] = 1
        s = _scale(self._together_scores(have)) + 0.1 * self.popular / max(self.popular.max(), 1)
        s[have > 0] = -np.inf
        return [int(i) for i in np.argsort(-s, kind="stable")[:k]]

    # ---------------- personal scores
    def scores(self, customer, method: str = "hybrid") -> np.ndarray:
        """A score per product for one customer (higher = recommend first)."""
        pop = self.popular / max(self.popular.max(), 1)
        if method == "popular" or customer not in self.customer_ids:
            return pop  # unknown or brand-new customers get the best sellers
        history = self.owned[self.customer_ids.index(customer)]
        signals = {
            "own": history / max(history.max(), 1),
            "taste": _scale((history > 0).astype(float) @ self.taste),
            "together": _scale(self._together_scores(history)),
        }
        if method in signals:
            return signals[method] + 1e-3 * pop  # popularity only breaks ties
        return (
            W_OWN * signals["own"]
            + W_TASTE * signals["taste"]
            + W_TOGETHER * signals["together"]
            + W_POPULAR * pop
        )

    def recommend(self, customer, k: int = 5, method: str = "hybrid", new_only: bool = False) -> list[int]:
        """Top-k product indexes. new_only=True skips products the customer already bought (cross-sell)."""
        s = self.scores(customer, method).astype(float).copy()
        if new_only and customer in self.customer_ids:
            s[self.owned[self.customer_ids.index(customer)] > 0] = -np.inf
        top = np.argsort(-s, kind="stable")[:k]
        return [int(i) for i in top if np.isfinite(s[i])]


def _scale(x: np.ndarray) -> np.ndarray:
    m = x.max() if x.size else 0
    return x / m if m > 0 else x
