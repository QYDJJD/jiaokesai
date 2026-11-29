from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix

from .v2_scenario import ScenarioV2
from .v2_simulator import ActionV2, StateV2


@dataclass(frozen=True)
class MilpGuidance:
    """Optional high-level parameters for Stage 2 PPO-guided rolling MILP."""

    bus_reserve_ratio: float = 0.0  # fraction of currently available buses reserved for future slots
    corridor_weights: tuple[float, ...] | None = None  # relative urgency per corridor
    overflow_penalty_scale: float = 1.0
    cost_weight_scale: float = 1.0
    allow_bay_congestion: bool = True


def solve_horizon_milp(
    *,
    num_corridors: int,
    horizon: int,
    step_minutes: int,
    initial_queue: tuple[float, ...],
    arrivals: list[tuple[float, ...]],
    metro_capacity: list[tuple[float, ...]],
    buses_available_now: int,
    bus_returns_future: list[int],
    bus_response_remaining: int,
    bus_cycle_slots: tuple[int, ...],
    bus_capacity: float,
    bus_cost: tuple[float, ...],
    bus_bay_nominal: int,
    bus_bay_hard_cap: int,
    bay_congestion_surcharge: float,
    taxi_available: list[int],
    taxi_capacity: float,
    taxi_cost: tuple[float, ...],
    corridor_safety_capacity: tuple[float, ...],
    hub_safety_capacity: float,
    guidance: MilpGuidance = MilpGuidance(),
    time_limit: float = 2.0,
) -> list[ActionV2]:
    """Solve a multi-corridor rolling-horizon MILP and return the planned actions."""
    C, H = num_corridors, horizon
    # Per (t, c) variables:
    # 0: metro_people, 1: bus_people, 2: taxi_people, 3: queue_after,
    # 4: corridor_overflow, 5: buses_int, 6: taxis_int
    # Per t variables:
    # 7: hub_overflow, 8: bay_excess_buses, 9: bus_available_after
    n_tc = 7 * H * C
    n_t = 3 * H
    n = n_tc + n_t

    def idx_tc(block: int, t: int, c: int) -> int:
        return (block * H + t) * C + c

    def idx_t(block: int, t: int) -> int:
        # block in {0: hub_ov, 1: bay_excess, 2: bus_avail_after}
        return n_tc + block * H + t

    c_weights = guidance.corridor_weights if guidance.corridor_weights is not None else (1.0,) * C
    ov_scale = guidance.overflow_penalty_scale
    cost_scale = guidance.cost_weight_scale

    obj = np.zeros(n, dtype=float)
    for t in range(H):
        # Slightly higher priority on earlier periods avoids artificial postponement
        for c in range(C):
            w_c = float(c_weights[c])
            # Trapezoidal wait proxy: queue_after contributes to step t and t+1 waiting
            obj[idx_tc(3, t, c)] = step_minutes * w_c
            obj[idx_tc(4, t, c)] = 450.0 * ov_scale * w_c
            obj[idx_tc(5, t, c)] = float(bus_cost[c]) * 0.25 * cost_scale
            obj[idx_tc(6, t, c)] = float(taxi_cost[c]) * 0.25 * cost_scale
        obj[idx_t(0, t)] = 500.0 * ov_scale
        # Bay congestion penalty: reflects both surcharge and implicit turnaround/boarding loss
        obj[idx_t(1, t)] = (bay_congestion_surcharge * 0.25 * cost_scale) + 320.0
    # Terminal backlog penalty at end of horizon
    for c in range(C):
        obj[idx_tc(3, H - 1, c)] += 160.0 * float(c_weights[c])

    lower = np.zeros(n, dtype=float)
    upper = np.full(n, np.inf, dtype=float)
    integrality = np.zeros(n, dtype=int)

    for t in range(H):
        bus_allowed = t >= bus_response_remaining
        bay_cap_t = bus_bay_hard_cap if guidance.allow_bay_congestion else bus_bay_nominal
        for c in range(C):
            upper[idx_tc(0, t, c)] = float(metro_capacity[t][c])
            upper[idx_tc(5, t, c)] = float(bay_cap_t) if bus_allowed else 0.0
            upper[idx_tc(6, t, c)] = float(taxi_available[t])
            integrality[idx_tc(5, t, c)] = 1
            integrality[idx_tc(6, t, c)] = 1
        upper[idx_t(1, t)] = float(max(0, bay_cap_t - bus_bay_nominal))

    rows: list[tuple[dict[int, float], float, float]] = []

    # 1. Corridor queue conservation
    for t in range(H):
        for c in range(C):
            terms = {
                idx_tc(0, t, c): 1.0,
                idx_tc(1, t, c): 1.0,
                idx_tc(2, t, c): 1.0,
                idx_tc(3, t, c): 1.0,
            }
            rhs = float(arrivals[t][c])
            if t == 0:
                rhs += float(initial_queue[c])
            else:
                terms[idx_tc(3, t - 1, c)] = -1.0
            rows.append((terms, rhs, rhs))

    # 2. Mode capacities & corridor safety overflow
    for t in range(H):
        for c in range(C):
            rows.append(({idx_tc(1, t, c): 1.0, idx_tc(5, t, c): -float(bus_capacity)}, -np.inf, 0.0))
            rows.append(({idx_tc(2, t, c): 1.0, idx_tc(6, t, c): -float(taxi_capacity)}, -np.inf, 0.0))
            rows.append(({idx_tc(3, t, c): 1.0, idx_tc(4, t, c): -1.0}, -np.inf, float(corridor_safety_capacity[c])))

        # Hub safety overflow
        hub_terms = {idx_tc(3, t, c): 1.0 for c in range(C)}
        hub_terms[idx_t(0, t)] = -1.0
        rows.append((hub_terms, -np.inf, float(hub_safety_capacity)))

        # Shared taxi supply across corridors
        taxi_terms = {idx_tc(6, t, c): 1.0 for c in range(C)}
        rows.append((taxi_terms, -np.inf, float(taxi_available[t])))

        # Bus bay hard cap and soft nominal threshold (bay_excess >= sum_c buses - bay_nominal)
        bay_cap_t = bus_bay_hard_cap if guidance.allow_bay_congestion else bus_bay_nominal
        bus_sum_terms = {idx_tc(5, t, c): 1.0 for c in range(C)}
        rows.append((dict(bus_sum_terms), -np.inf, float(bay_cap_t)))
        bay_ex_terms = dict(bus_sum_terms)
        bay_ex_terms[idx_t(1, t)] = -1.0
        rows.append((bay_ex_terms, -np.inf, float(bus_bay_nominal)))

    # 3. Bus fleet balance across time with corridor-specific turnaround cycles
    # avail[t] = avail[t-1] + external_returns[t] + sum_{c: t - cycle[c] >= 0} buses[t - cycle[c], c] - sum_c buses[t, c]
    for t in range(H):
        terms: dict[int, float] = {idx_t(2, t): 1.0}
        for c in range(C):
            terms[idx_tc(5, t, c)] = terms.get(idx_tc(5, t, c), 0.0) + 1.0
            k = t - bus_cycle_slots[c]
            if k >= 0:
                terms[idx_tc(5, k, c)] = terms.get(idx_tc(5, k, c), 0.0) - 1.0
        if t == 0:
            rhs = float(buses_available_now)
        else:
            terms[idx_t(2, t - 1)] = -1.0
            rhs = float(bus_returns_future[t - 1]) if (t - 1) < len(bus_returns_future) else 0.0
        rows.append((terms, rhs, rhs))

    # Optional Stage-2 reserve constraint on t=0
    if guidance.bus_reserve_ratio > 0.0 and bus_response_remaining == 0:
        max_use_t0 = max(0, math.floor(buses_available_now * (1.0 - guidance.bus_reserve_ratio)))
        rows.append(({idx_tc(5, 0, c): 1.0 for c in range(C)}, -np.inf, float(max_use_t0)))

    A = lil_matrix((len(rows), n), dtype=float)
    lo = np.empty(len(rows), dtype=float)
    hi = np.empty(len(rows), dtype=float)
    for r, (terms, r_lo, r_hi) in enumerate(rows):
        for col, val in terms.items():
            A[r, col] = val
        lo[r] = r_lo
        hi[r] = r_hi

    res = milp(
        c=obj,
        integrality=integrality,
        bounds=Bounds(lower, upper),
        constraints=LinearConstraint(A.tocsr(), lo, hi),
        options={"time_limit": time_limit, "mip_rel_gap": 0.005},
    )
    if res.x is None:
        # Guard against occasional HiGHS 1.8 presolve false-infeasibility on tiny horizons
        res = milp(
            c=obj,
            integrality=integrality,
            bounds=Bounds(lower, upper),
            constraints=LinearConstraint(A.tocsr(), lo, hi),
            options={"time_limit": time_limit, "mip_rel_gap": 0.005, "presolve": False},
        )
    if res.x is None:
        raise RuntimeError(f"v2 MILP failed: status={res.status}, message={res.message}")

    x = res.x
    actions: list[ActionV2] = []
    for t in range(H):
        actions.append(
            ActionV2(
                metro_people=tuple(max(0.0, float(x[idx_tc(0, t, c)])) for c in range(C)),
                buses_dispatched=tuple(max(0, int(round(x[idx_tc(5, t, c)]))) for c in range(C)),
                taxi_vehicles=tuple(max(0, int(round(x[idx_tc(6, t, c)]))) for c in range(C)),
            )
        )
    return actions


class OracleMilpPolicyV2:
    """Full-horizon closed-loop MILP with exact true future knowledge (theoretical upper bound)."""

    name = "全知MILP(上界)"

    def __init__(self):
        self.scenario: ScenarioV2 | None = None

    def reset(self, scenario: ScenarioV2) -> None:
        self.scenario = scenario

    def act(self, state: StateV2) -> ActionV2:
        assert self.scenario is not None
        s = self.scenario
        t0 = state.period
        H = s.periods - t0
        resp_rem = max(0, s.bus_response_slots - t0)
        plan = solve_horizon_milp(
            num_corridors=s.num_corridors,
            horizon=H,
            step_minutes=s.step_minutes,
            initial_queue=state.queue_before_arrival,
            arrivals=list(s.arrivals[t0:]),
            metro_capacity=list(s.metro_capacity[t0:]),
            buses_available_now=state.buses_available if resp_rem == 0 else s.bus_fleet,
            bus_returns_future=list(state.bus_returns_schedule),
            bus_response_remaining=resp_rem,
            bus_cycle_slots=s.bus_cycle_slots,
            bus_capacity=s.bus_capacity,
            bus_cost=s.bus_cost,
            bus_bay_nominal=s.bus_bay_nominal,
            bus_bay_hard_cap=s.bus_bay_hard_cap,
            bay_congestion_surcharge=s.bay_congestion_surcharge,
            taxi_available=list(s.taxi_available[t0:]),
            taxi_capacity=s.taxi_capacity,
            taxi_cost=s.taxi_cost,
            corridor_safety_capacity=s.corridor_safety_capacity,
            hub_safety_capacity=s.hub_safety_capacity,
            time_limit=2.0,
        )
        return plan[0]


class RollingMilpPolicyV2:
    """Same-information Rolling-Horizon MILP (MPC) supporting blind vs scenario-completed ablation."""

    def __init__(
        self,
        mode: Literal["fixed_indicators_only", "scenario_completed"] = "scenario_completed",
        lookahead: int = 8,
        forecast_noise: float = 0.10,
        seed: int = 42,
    ):
        self.mode = mode
        self.lookahead = lookahead
        self.forecast_noise = forecast_noise
        self.seed = seed
        self.name = (
            "仅固定指标+滚动MILP"
            if mode == "fixed_indicators_only"
            else "情景补全+滚动MILP"
        )
        self.scenario: ScenarioV2 | None = None
        self.rng = np.random.default_rng(seed)

    def reset(self, scenario: ScenarioV2) -> None:
        self.scenario = scenario
        # Deterministic per-scenario noise stream for fair comparison across policies
        h = abs(hash((self.seed, scenario.scenario_id))) % (2**32)
        self.rng = np.random.default_rng(h)

    def _build_forecast(self, state: StateV2):
        assert self.scenario is not None
        s = self.scenario
        t0 = state.period
        H = min(self.lookahead, s.periods - t0)
        C = s.num_corridors

        arrivals_f: list[tuple[float, ...]] = []
        metro_f: list[tuple[float, ...]] = []
        taxi_f: list[int] = []

        if self.mode == "fixed_indicators_only":
            # Blind MPC: knows current period's actual queue & current metro/taxi,
            # but for future slots relies ONLY on static fixed-indicator assumptions:
            # - assumes average OD shares [0.48, 0.32, 0.20]
            # - assumes smooth decaying arrival tail based on current total arrival
            # - assumes nominal metro schedule, nominal bus cycles, nominal bus cap (50), nominal safety caps
            curr_total_arr = sum(state.arrivals)
            assumed_metro = s.assumed_metro_capacity or s.metro_capacity
            for h in range(H):
                t = t0 + h
                if h == 0:
                    arrivals_f.append(state.arrivals)
                    metro_f.append(state.metro_capacity)
                    taxi_f.append(state.taxi_available)
                else:
                    # Naive exponential decay of current arrival split by default OD shares
                    est_total = max(100.0, curr_total_arr * (0.85**h))
                    arrivals_f.append(tuple(est_total * s.assumed_od_shares[c] for c in range(C)))
                    metro_f.append(assumed_metro[t])
                    taxi_f.append(max(10, int(round(state.taxi_available * (0.95**h)))))

            bus_cycles = s.assumed_bus_cycle_slots
            bus_cap = s.assumed_bus_capacity
            corr_safety = s.assumed_corridor_safety_capacity or s.corridor_safety_capacity
            hub_safety = float(round(sum(corr_safety) * 0.90))
        else:
            # Scenario-completed MPC: scenario library recommended dynamic indicators
            # provide directional arrival wave forecast (with realistic distance-growing noise),
            # measured corridor road turnaround cycles, luggage-adjusted bus capacity,
            # confirmed metro extension/cutoff schedule, and updated corridor safety zones.
            for h in range(H):
                t = t0 + h
                if h == 0:
                    arrivals_f.append(state.arrivals)
                    metro_f.append(state.metro_capacity)
                    taxi_f.append(state.taxi_available)
                else:
                    err = self.forecast_noise * (1.0 + 0.25 * (h - 1))
                    a_row = tuple(
                        max(0.0, s.arrivals[t][c] * (1.0 + float(self.rng.normal(0.0, err))))
                        for c in range(C)
                    )
                    m_row = tuple(
                        max(0.0, s.metro_capacity[t][c] * (1.0 + float(self.rng.normal(0.0, err * 0.5))))
                        for c in range(C)
                    )
                    tx = max(
                        5,
                        int(round(s.taxi_available[t] * (1.0 + float(self.rng.normal(0.0, err * 0.6))))),
                    )
                    arrivals_f.append(a_row)
                    metro_f.append(m_row)
                    taxi_f.append(tx)

            # Realistically reveal road turnaround & luggage derating after 1 observation slot (t >= 1)
            bus_cycles = s.bus_cycle_slots if t0 >= 1 else s.assumed_bus_cycle_slots
            bus_cap = s.bus_capacity if t0 >= 1 else s.assumed_bus_capacity
            corr_safety = s.corridor_safety_capacity
            hub_safety = s.hub_safety_capacity

        return H, arrivals_f, metro_f, taxi_f, bus_cycles, bus_cap, corr_safety, hub_safety

    def act(self, state: StateV2) -> ActionV2:
        assert self.scenario is not None
        s = self.scenario
        t0 = state.period
        (
            H,
            arrivals_f,
            metro_f,
            taxi_f,
            bus_cycles,
            bus_cap,
            corr_safety,
            hub_safety,
        ) = self._build_forecast(state)

        resp_rem = max(0, s.bus_response_slots - t0)
        plan = solve_horizon_milp(
            num_corridors=s.num_corridors,
            horizon=H,
            step_minutes=s.step_minutes,
            initial_queue=state.queue_before_arrival,
            arrivals=arrivals_f,
            metro_capacity=metro_f,
            buses_available_now=state.buses_available if resp_rem == 0 else s.bus_fleet,
            bus_returns_future=list(state.bus_returns_schedule),
            bus_response_remaining=resp_rem,
            bus_cycle_slots=bus_cycles,
            bus_capacity=bus_cap,
            bus_cost=s.bus_cost,
            bus_bay_nominal=s.bus_bay_nominal,
            bus_bay_hard_cap=s.bus_bay_hard_cap,
            bay_congestion_surcharge=s.bay_congestion_surcharge,
            taxi_available=taxi_f,
            taxi_capacity=s.taxi_capacity,
            taxi_cost=s.taxi_cost,
            corridor_safety_capacity=corr_safety,
            hub_safety_capacity=hub_safety,
            time_limit=1.5,
        )
        return plan[0]
