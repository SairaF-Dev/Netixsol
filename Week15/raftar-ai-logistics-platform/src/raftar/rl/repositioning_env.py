"""Task 3: Gymnasium Environment for Proactive Multi-Hub Rider Repositioning."""

from __future__ import annotations

import math
from typing import Any
import gymnasium as gym
from gymnasium import spaces
import numpy as np

# 6 Core Lahore Hub Zones:
# 0: HUB_DH5 (DHA Phase 5 - Residential Dinner/Iftar surge)
# 1: HUB_GUL (Gulberg III - Commercial Lunch surge, Evening surplus)
# 2: HUB_JHR (Johar Town - Suburban Dinner/Iftar surge)
# 3: HUB_MDL (Model Town - Mixed/Commercial Midday, Evening surplus)
# 4: HUB_SMN (Samanabad - Central Daytime, Pre-Iftar surplus)
# 5: HUB_WPD (Wapda Town - Suburban Evening/Iftar surge)
RL_HUB_IDS = ["HUB_DH5", "HUB_GUL", "HUB_JHR", "HUB_MDL", "HUB_SMN", "HUB_WPD"]

# 12 Directed OSRM Repositioning Corridors (src_idx, dst_idx) + Action 0 = HOLD (No-Op)
REPOSITION_CORRIDORS: list[tuple[int, int] | None] = [
    None,        # 0: HOLD / No repositioning (0 deadhead km)
    (1, 0),      # 1: Gulberg III -> DHA Phase 5
    (1, 2),      # 2: Gulberg III -> Johar Town
    (3, 0),      # 3: Model Town -> DHA Phase 5
    (3, 2),      # 4: Model Town -> Johar Town
    (3, 5),      # 5: Model Town -> Wapda Town
    (4, 2),      # 6: Samanabad -> Johar Town
    (4, 5),      # 7: Samanabad -> Wapda Town
    (0, 1),      # 8: DHA Phase 5 -> Gulberg III (Morning/Lunch return)
    (2, 1),      # 9: Johar Town -> Gulberg III (Morning/Lunch return)
    (2, 3),      # 10: Johar Town -> Model Town
    (5, 3),      # 11: Wapda Town -> Model Town
    (2, 4),      # 12: Johar Town -> Samanabad
]

# Real Lahore OSRM Hub-to-Hub Road Distances (km) & Drive Times (mins) across the 6 hubs
DEFAULT_HUB_OSRM_KM = np.array(
    [
        [0.0, 9.4, 15.8, 10.6, 15.9, 19.2],   # HUB_DH5
        [9.6, 0.0, 9.2, 4.9, 7.1, 13.8],      # HUB_GUL
        [16.1, 9.0, 0.0, 6.2, 7.8, 5.4],      # HUB_JHR
        [10.8, 5.1, 6.0, 0.0, 6.9, 9.8],      # HUB_MDL
        [16.2, 7.3, 7.6, 7.0, 0.0, 11.4],     # HUB_SMN
        [19.5, 13.6, 5.2, 9.9, 11.6, 0.0],    # HUB_WPD
    ],
    dtype=np.float32,
)

# Base hourly demand curves by hub archetype (Commercial Lunch vs Suburban Residential Evening/Iftar)
_COMM_REGULAR = np.array(
    [0.2, 0.1, 0.1, 0.1, 0.1, 0.2, 0.4, 0.8, 1.3, 1.8, 2.3, 3.4,
     4.6, 4.8, 3.8, 2.2, 1.5, 1.4, 1.5, 1.7, 1.6, 1.2, 0.8, 0.4], dtype=np.float32
)
_SUBURB_REGULAR = np.array(
    [0.5, 0.3, 0.1, 0.1, 0.1, 0.1, 0.2, 0.4, 0.6, 0.8, 1.0, 1.4,
     1.8, 1.9, 1.6, 1.5, 1.8, 2.3, 3.5, 4.7, 5.1, 4.4, 2.8, 1.4], dtype=np.float32
)
_COMM_RAMADAN = np.array(
    [0.5, 0.7, 1.1, 0.9, 0.2, 0.1, 0.1, 0.2, 0.4, 0.7, 1.0, 1.3,
     1.5, 1.6, 1.5, 1.4, 1.6, 1.7, 1.2, 1.1, 1.6, 1.8, 1.3, 0.8], dtype=np.float32
)
_SUBURB_RAMADAN = np.array(
    [1.1, 1.6, 2.8, 2.4, 0.4, 0.1, 0.1, 0.1, 0.2, 0.3, 0.5, 0.7,
     0.9, 1.1, 1.5, 2.8, 5.6, 6.4, 2.4, 1.6, 2.7, 3.2, 2.4, 1.5], dtype=np.float32
)


class LahoreRepositioningEnv(gym.Env):
    """
    Gymnasium environment modeling 24-hour (72 x 20-min steps) multi-hub rider repositioning
    across 6 Lahore zones under Regular, Ramadan Pre-Iftar, Sale, and Sudden Flash-Rain regimes.

    State (30 dims, Box):
      - [0..5]:   Idle riders currently available at each hub (/ 30.0)
      - [6..11]:  Unassigned backlog orders waiting at each hub (/ 25.0)
      - [12..17]: Day 2 H3 60-min ahead demand forecast per hub (/ 35.0)
      - [18..23]: Riders returning/repositioning into each hub next step (/ 25.0)
      - [24..29]: [hour_sin, hour_cos, is_ramadan, is_pre_iftar, is_rain_now, is_sale_day]

    Action (Discrete(13)):
      - 0: HOLD (no empty repositioning deadhead)
      - 1..12: Reposition up to `move_batch_size=4` idle riders along OSRM corridor `(u -> v)`.
    """

    metadata = {"render_modes": []}

    def __init__(
        self,
        hub_dist_km: np.ndarray | None = None,
        forced_regime: str | None = None,
        move_batch_size: int = 4,
        seed: int = 42,
    ) -> None:
        super().__init__()
        self.n_hubs = 6
        self.steps_per_day = 72  # 20-minute decision epochs across 24h
        self.move_batch_size = move_batch_size
        self.forced_regime = forced_regime
        self.hub_dist_km = (
            hub_dist_km.astype(np.float32)
            if hub_dist_km is not None and hub_dist_km.shape == (6, 6)
            else DEFAULT_HUB_OSRM_KM.copy()
        )

        # Hub archetypes: 1=Gulberg, 3=ModelTown, 4=Samanabad are Commercial/Central;
        # 0=DHA Ph5, 2=JoharTown, 5=WapdaTown are Suburban Residential!
        self.is_suburban = np.array([True, False, True, False, False, True], dtype=bool)
        self.base_scale = np.array([3.3, 3.6, 3.8, 3.1, 2.7, 2.9], dtype=np.float32)
        self.init_fleet = np.array([15, 22, 16, 19, 16, 14], dtype=np.int32)

        self.observation_space = spaces.Box(
            low=-3.0,
            high=6.0,
            shape=(30,),
            dtype=np.float32,
        )
        self.action_space = spaces.Discrete(len(REPOSITION_CORRIDORS))

        self._rng = np.random.default_rng(seed)
        self.step_idx = 0
        self.regime = "Regular_Peak"
        self.is_ramadan = False
        self.is_sale = False
        self.rain_steps: set[int] = set()
        self.unforecasted_flash_rain = False

        self.idle_riders = self.init_fleet.copy()
        self.returning_1step = np.zeros(self.n_hubs, dtype=np.int32)
        self.returning_2step = np.zeros(self.n_hubs, dtype=np.int32)
        self.backlog = np.zeros(self.n_hubs, dtype=np.int32)
        self.true_demand_schedule = np.zeros((self.steps_per_day, self.n_hubs), dtype=np.float32)
        self.forecast_schedule = np.zeros((self.steps_per_day, self.n_hubs), dtype=np.float32)

        self.ep_stats: dict[str, float] = {}

    def _build_day_demand_and_forecast(self) -> None:
        regimes = ["Regular_Peak", "Ramadan_Iftar", "Sale_Surge", "Flash_Rain_Shock"]
        if self.forced_regime is not None:
            self.regime = self.forced_regime
        else:
            self.regime = str(self._rng.choice(regimes, p=[0.35, 0.35, 0.15, 0.15]))

        self.is_ramadan = self.regime == "Ramadan_Iftar"
        self.is_sale = self.regime == "Sale_Surge"
        self.unforecasted_flash_rain = self.regime == "Flash_Rain_Shock"
        self.rain_steps = set()

        if self.unforecasted_flash_rain:
            start_s = int(self._rng.integers(51, 56))  # sudden 17:00-18:20 cloudburst
            self.rain_steps = set(range(start_s, min(self.steps_per_day, start_s + 9)))

        for s in range(self.steps_per_day):
            hr = s // 3
            for h in range(self.n_hubs):
                if self.is_ramadan:
                    curve_val = _SUBURB_RAMADAN[hr] if self.is_suburban[h] else _COMM_RAMADAN[hr]
                else:
                    curve_val = _SUBURB_REGULAR[hr] if self.is_suburban[h] else _COMM_REGULAR[hr]

                lam = float(curve_val * self.base_scale[h])
                if self.is_sale:
                    lam *= 1.28

                # Forecast knows calendar/Ramadan/Sale, NOT sudden unforecasted flash-rain shock!
                f_noise = float(self._rng.normal(1.0, 0.08))
                self.forecast_schedule[s, h] = max(0.1, lam * f_noise)

                if s in self.rain_steps:
                    # Simultaneous citywide surge during unpredicted cloudburst
                    lam *= 1.42
                self.true_demand_schedule[s, h] = max(0.1, lam)

    def _get_obs(self) -> np.ndarray:
        s = min(self.step_idx, self.steps_per_day - 1)
        hr_float = (s * 20.0) / 60.0
        hr_sin = math.sin(2.0 * math.pi * hr_float / 24.0)
        hr_cos = math.cos(2.0 * math.pi * hr_float / 24.0)

        # Next 2 steps (40 min) cumulative forecasted orders per hub (from Day 2 H3 demand model)
        s_end = min(self.steps_per_day, s + 2)
        next_40m_fcst = np.sum(self.forecast_schedule[s:s_end], axis=0)
        if s_end - s < 2:
            next_40m_fcst = next_40m_fcst * (2.0 / max(1, s_end - s))

        # Net projected supply-minus-demand gap per hub (negative = upcoming deficit!)
        projected_gap = (self.idle_riders.astype(np.float32) + 0.5 * self.returning_1step.astype(np.float32)) - (
            self.backlog.astype(np.float32) + next_40m_fcst.astype(np.float32)
        )

        is_pre_iftar = 1.0 if (self.is_ramadan and 44 <= s <= 53) else 0.0
        is_rain_now = 1.0 if (s in self.rain_steps) else 0.0

        obs = np.concatenate(
            [
                self.idle_riders.astype(np.float32) / 30.0,
                self.backlog.astype(np.float32) / 25.0,
                next_40m_fcst.astype(np.float32) / 25.0,
                projected_gap / 20.0,
                np.array(
                    [
                        hr_sin,
                        hr_cos,
                        1.0 if self.is_ramadan else 0.0,
                        is_pre_iftar,
                        is_rain_now,
                        1.0 if self.is_sale else 0.0,
                    ],
                    dtype=np.float32,
                ),
            ]
        )
        return np.clip(obs, -3.0, 6.0).astype(np.float32)

    def reset(
        self,
        *,
        seed: int | None = None,
        options: dict[str, Any] | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        super().reset(seed=seed)
        if seed is not None:
            self._rng = np.random.default_rng(seed)
        if options and "regime" in options:
            self.forced_regime = str(options["regime"])

        self.step_idx = 0
        self.idle_riders = self.init_fleet.copy()
        self.returning_1step.fill(0)
        self.returning_2step.fill(0)
        self.backlog.fill(0)
        self._build_day_demand_and_forecast()

        self.ep_stats = {
            "orders_arrived": 0.0,
            "served_on_time": 0.0,
            "served_late": 0.0,
            "dropped_overflow": 0.0,
            "reposition_km": 0.0,
            "reposition_moves": 0.0,
            "total_wait_mins": 0.0,
            "total_reward": 0.0,
        }
        return self._get_obs(), {"regime": self.regime}

    def step(self, action: int) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        act = int(action)
        s = self.step_idx
        is_raining = s in self.rain_steps

        # 1. Advance returning riders pipeline into idle pool
        self.idle_riders += self.returning_1step
        self.returning_1step = self.returning_2step.copy()
        self.returning_2step.fill(0)

        # 2. Execute proactive repositioning action BEFORE new 20-min demand wave hits
        reposition_km = 0.0
        invalid_pen = 0.0
        corridor = REPOSITION_CORRIDORS[act]
        if corridor is not None:
            u, v = corridor
            # Keep a minimum safety floor of 4 riders at origin hub unless completely idle
            movable = max(0, int(self.idle_riders[u]) - 4)
            n_move = min(self.move_batch_size, movable)
            if n_move <= 0:
                invalid_pen = 1.0
            else:
                self.idle_riders[u] -= n_move
                d_km = float(self.hub_dist_km[u, v])
                reposition_km = d_km * n_move
                self.ep_stats["reposition_km"] += reposition_km
                self.ep_stats["reposition_moves"] += 1.0
                # Short corridors (<11 km in clear weather) arrive within the 20m epoch;
                # long corridors or rain-soaked streets take a full epoch before joining `v`!
                if d_km <= 11.5 and not is_raining:
                    self.idle_riders[v] += n_move
                else:
                    self.returning_1step[v] += n_move

        # 3. Realize stochastic Poisson demand for current 20-min window
        arrivals = self._rng.poisson(self.true_demand_schedule[s]).astype(np.int32)
        self.ep_stats["orders_arrived"] += float(np.sum(arrivals))

        # Effective service throughput per available rider in a 20m window (rain slows trips down!)
        orders_per_rider = 1.0 if not is_raining else 0.75

        step_on_time = 0
        step_late = 0
        step_dropped = 0
        step_wait_mins = 0.0

        for h in range(self.n_hubs):
            prev_q = int(self.backlog[h])
            new_q = int(arrivals[h])
            cap = int(math.floor(float(self.idle_riders[h]) * orders_per_rider))

            # Serve carryover backlog first (already delayed >= 20 min -> counts as late!)
            serve_prev = min(prev_q, cap)
            rem_cap = cap - serve_prev
            rem_prev = prev_q - serve_prev

            # Serve fresh arrivals on-time!
            serve_fresh = min(new_q, rem_cap)
            unserved_fresh = new_q - serve_fresh

            riders_used = min(
                int(self.idle_riders[h]),
                int(math.ceil((serve_prev + serve_fresh) / max(orders_per_rider, 0.5))),
            )
            self.idle_riders[h] -= riders_used
            # Riders return to their hub after completing deliveries (1 step in clear, 2 steps in rain)
            if not is_raining:
                self.returning_1step[h] += riders_used
            else:
                half = riders_used // 2
                self.returning_1step[h] += half
                self.returning_2step[h] += riders_used - half

            # Orders waiting > 2 epochs cancel/spill
            dropped_h = rem_prev
            next_backlog = min(28, unserved_fresh)
            dropped_h += max(0, unserved_fresh - next_backlog)
            self.backlog[h] = next_backlog

            step_on_time += serve_fresh
            step_late += serve_prev
            step_dropped += dropped_h
            step_wait_mins += serve_fresh * 4.0 + serve_prev * 24.0 + next_backlog * 14.0

        self.ep_stats["served_on_time"] += float(step_on_time)
        self.ep_stats["served_late"] += float(step_late)
        self.ep_stats["dropped_overflow"] += float(step_dropped)
        self.ep_stats["total_wait_mins"] += float(step_wait_mins)

        # Economic + SLA reward normalized to stable RL scale
        raw_reward = (
            +1.8 * step_on_time
            - 4.5 * step_late
            - 9.0 * step_dropped
            - 0.30 * reposition_km
            - 1.5 * invalid_pen
        )
        reward = float(raw_reward / 25.0)
        self.ep_stats["total_reward"] += reward

        self.step_idx += 1
        terminated = self.step_idx >= self.steps_per_day
        truncated = False

        info: dict[str, Any] = {"regime": self.regime}
        if terminated:
            tot_served = max(1.0, self.ep_stats["served_on_time"] + self.ep_stats["served_late"])
            tot_demand = max(1.0, self.ep_stats["orders_arrived"])
            info["episode_summary"] = {
                "regime": self.regime,
                "total_reward": round(self.ep_stats["total_reward"], 3),
                "on_time_pct": round(self.ep_stats["served_on_time"] / tot_demand * 100.0, 2),
                "avg_wait_mins": round(self.ep_stats["total_wait_mins"] / tot_served, 2),
                "reposition_km": round(self.ep_stats["reposition_km"], 2),
                "reposition_moves": int(self.ep_stats["reposition_moves"]),
                "dropped_overflow": int(self.ep_stats["dropped_overflow"]),
                "total_cost_pkr": round(
                    self.ep_stats["reposition_km"] * 28.0
                    + self.ep_stats["served_late"] * 65.0
                    + self.ep_stats["dropped_overflow"] * 220.0,
                    1,
                ),
            }

        return self._get_obs(), reward, terminated, truncated, info
