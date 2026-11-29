from __future__ import annotations

from dataclasses import replace
import math
from typing import Any

import gymnasium as gym
from gymnasium import spaces
import numpy as np

from .v2_milp import MilpGuidance, solve_horizon_milp
from .v2_scenario import ScenarioV2, sample_v2_scenario
from .v2_simulator import ActionV2, StateV2, _scale_integer_alloc


def sample_shock_scenario_v2(
    rng: np.random.Generator,
    scenario_id: str = "V2_SHOCK",
    profile: str | None = None,
) -> tuple[ScenarioV2, dict[str, Any]]:
    """Sample a v2 scenario with realistic high-uncertainty sudden shocks.

    Shocks represent unforecasted secondary rail arrival surges or sudden metro
    disruptions that occur mid-evacuation, where myopic point-forecast MPC can be
    caught without bus reserves or trapped in boarding-bay congestion.
    """
    base = sample_v2_scenario(rng, scenario_id=scenario_id, profile=profile)
    T, C = base.periods, base.num_corridors

    # Build a point forecast that may miss a sudden mid-window shock
    arrivals = [list(row) for row in base.arrivals]
    metro = [list(row) for row in base.metro_capacity]

    shock_period = int(rng.integers(5, 11))
    shock_corridor = int(rng.choice([0, 2], p=[0.45, 0.55]))
    shock_surge = float(rng.integers(450, 950))
    metro_shock = bool(rng.random() < 0.65)

    # True scenario has the shock; baseline point forecast under-predicts it until 1 slot before
    true_arrivals = [list(row) for row in arrivals]
    true_arrivals[shock_period][shock_corridor] += shock_surge
    if shock_period + 1 < T:
        true_arrivals[shock_period + 1][shock_corridor] += shock_surge * 0.55

    true_metro = [list(row) for row in metro]
    if metro_shock:
        for t in range(shock_period, min(T, shock_period + 3)):
            true_metro[t][shock_corridor] *= 0.25

    # Tighter fleet and safety margin to create real resource-reservation trade-offs
    tight_fleet = max(24, int(round(base.bus_fleet * 0.85)))
    tight_corr_safety = tuple(float(round(v * 0.82)) for v in base.corridor_safety_capacity)
    tight_hub_safety = float(round(sum(tight_corr_safety) * 0.88))

    shocked = replace(
        base,
        arrivals=tuple(tuple(row) for row in true_arrivals),
        metro_capacity=tuple(tuple(row) for row in true_metro),
        bus_fleet=tight_fleet,
        corridor_safety_capacity=tight_corr_safety,
        hub_safety_capacity=tight_hub_safety,
        metadata={
            **base.metadata,
            "shock_period": shock_period,
            "shock_corridor": shock_corridor,
            "shock_surge": shock_surge,
            "metro_shock": metro_shock,
            "forecast_arrivals_baseline": [tuple(row) for row in arrivals],
            "forecast_metro_baseline": [tuple(row) for row in metro],
        },
    )
    shocked.validate()
    shock_info = {
        "shock_period": shock_period,
        "shock_corridor": shock_corridor,
        "shock_surge": shock_surge,
        "metro_shock": metro_shock,
    }
    return shocked, shock_info


def guidance_from_action(raw_action: np.ndarray) -> MilpGuidance:
    """Map 5-D continuous PPO action in [-1, 1] to structured MILP guidance."""
    a = np.clip(np.asarray(raw_action, dtype=float), -1.0, 1.0)
    u = (a + 1.0) / 2.0  # [0, 1]
    bus_reserve_ratio = 0.45 * float(u[0])
    # Corridor priority multipliers in [0.55, 2.25]
    c_weights = tuple(float(0.55 + 1.70 * u[1 + c]) for c in range(3))
    # bay_guard > 0 enforces nominal bay cap to avoid +1 cycle turnaround penalty
    allow_bay_congestion = bool(a[4] <= 0.10)
    return MilpGuidance(
        bus_reserve_ratio=bus_reserve_ratio,
        corridor_weights=c_weights,
        overflow_penalty_scale=1.0,
        cost_weight_scale=1.0,
        allow_bay_congestion=allow_bay_congestion,
    )


def fast_guided_allocation(
    s: ScenarioV2,
    state: StateV2,
    guidance: MilpGuidance,
) -> ActionV2:
    """Fast deterministic inner allocator obeying the same MilpGuidance semantics (<0.1ms/step).

    Used during high-speed PPO rollout training; at evaluation time, PPO's learned
    MilpGuidance can be plugged directly into exact integer solve_horizon_milp().
    """
    C = s.num_corridors
    weights = guidance.corridor_weights or (1.0,) * C

    # 1. Always utilize available corridor metro up to demand
    metro = [min(state.demand_available[c], state.metro_capacity[c]) for c in range(C)]
    residual = [max(0.0, state.demand_available[c] - metro[c]) for c in range(C)]

    # 2. Compute usable bus budget respecting reserve ratio and bay guard
    bay_cap = s.bus_bay_hard_cap if guidance.allow_bay_congestion else s.bus_bay_nominal
    usable_buses = min(
        bay_cap,
        max(0, math.floor(state.buses_available * (1.0 - guidance.bus_reserve_ratio))),
    )

    # Urgency score per corridor: weighted residual + overflow risk + turnaround efficiency
    eff_cap = s.bus_capacity * (0.90 if usable_buses > s.bus_bay_nominal else 1.0)
    urgency = []
    for c in range(C):
        ov_excess = max(0.0, residual[c] - s.corridor_safety_capacity[c] * 0.85)
        score = weights[c] * (residual[c] + 3.5 * ov_excess) / max(1.0, float(s.bus_cycle_slots[c]))
        urgency.append(score)

    buses = [0] * C
    if sum(urgency) > 0 and usable_buses > 0:
        needed = [math.ceil(residual[c] / max(1.0, eff_cap)) for c in range(C)]
        if sum(needed) <= usable_buses:
            buses = needed
        else:
            # Allocate buses iteratively to highest marginal urgency corridor with unmet need
            rem_b = usable_buses
            rem_need = list(needed)
            while rem_b > 0 and sum(rem_need) > 0:
                best_c = max(
                    (c for c in range(C) if rem_need[c] > 0),
                    key=lambda c: weights[c]
                    * (
                        max(0.0, residual[c] - buses[c] * eff_cap)
                        + 4.0 * max(0.0, residual[c] - buses[c] * eff_cap - s.corridor_safety_capacity[c] * 0.88)
                    )
                    / max(1.0, float(s.bus_cycle_slots[c])),
                )
                buses[best_c] += 1
                rem_need[best_c] -= 1
                rem_b -= 1

    # 3. Allocate shared taxis to remaining corridor demand prioritized by overflow risk & weights
    rem_after_bus = [max(0.0, residual[c] - buses[c] * eff_cap) for c in range(C)]
    taxis = [0] * C
    rem_taxis = state.taxi_available
    if sum(rem_after_bus) > 0 and rem_taxis > 0:
        order = sorted(
            range(C),
            key=lambda c: weights[c]
            * (
                rem_after_bus[c]
                + 5.0 * max(0.0, rem_after_bus[c] - s.corridor_safety_capacity[c] * 0.90)
            ),
            reverse=True,
        )
        for c in order:
            if rem_taxis <= 0:
                break
            need_t = math.ceil(rem_after_bus[c] / s.taxi_capacity)
            give = min(rem_taxis, need_t)
            taxis[c] = give
            rem_taxis -= give

    return ActionV2(
        metro_people=tuple(metro),
        buses_dispatched=tuple(buses),
        taxi_vehicles=tuple(taxis),
    )


def build_v2_observation(
    s: ScenarioV2,
    state: StateV2,
    forecast_arr: list[tuple[float, ...]],
    forecast_metro: list[tuple[float, ...]],
    shock_risk_signal: float,
    prev_action: np.ndarray,
) -> np.ndarray:
    """Build 42-D dynamic observation vector for PPO high-level guidance."""
    C = s.num_corridors
    t = state.period
    norm_d = max(1.0, s.total_demand / 4.0)

    vals: list[float] = [
        t / max(1, s.periods - 1),
        state.buses_available / max(1, s.bus_fleet),
        s.bus_bay_nominal / max(1, s.bus_fleet),
        state.taxi_available / 120.0,
        shock_risk_signal,
    ]
    # Per-corridor current state (3 * 5 = 15)
    for c in range(C):
        q_c = state.queue_before_arrival[c]
        cap_c = max(1.0, s.corridor_safety_capacity[c])
        vals.extend([
            q_c / cap_c,
            max(0.0, cap_c - state.demand_available[c]) / cap_c,
            state.arrivals[c] / norm_d,
            state.metro_capacity[c] / norm_d,
            s.bus_cycle_slots[c] / 8.0,
        ])
    # Next 2-step aggregated forecast per corridor (3 * 4 = 12)
    for c in range(C):
        f_a1 = forecast_arr[1][c] if len(forecast_arr) > 1 else 0.0
        f_a2 = sum(forecast_arr[h][c] for h in range(2, min(4, len(forecast_arr))))
        f_m1 = forecast_metro[1][c] if len(forecast_metro) > 1 else 0.0
        f_m2 = sum(forecast_metro[h][c] for h in range(2, min(4, len(forecast_metro))))
        vals.extend([f_a1 / norm_d, f_a2 / norm_d, f_m1 / norm_d, f_m2 / norm_d])

    # Next 5-step bus returns schedule (5)
    for h in range(5):
        ret = state.bus_returns_schedule[h] if h < len(state.bus_returns_schedule) else 0
        vals.append(ret / max(1, s.bus_fleet))

    # Previous action (5)
    vals.extend(float(x) for x in prev_action)
    obs = np.asarray(vals, dtype=np.float32)
    if obs.shape != (42,):
        raise AssertionError(f"Expected 42-D observation, got {obs.shape}")
    return np.clip(obs, -1.0, 5.0)


class HybridV2GuidanceEnv(gym.Env):
    """Gymnasium environment where PPO learns high-level MILP guidance under sudden shocks."""

    metadata = {"render_modes": []}
    observation_size = 42

    def __init__(self, seed: int | None = None, forecast_noise: float = 0.22):
        super().__init__()
        self.action_space = spaces.Box(-1.0, 1.0, shape=(5,), dtype=np.float32)
        self.observation_space = spaces.Box(-1.0, 5.0, shape=(self.observation_size,), dtype=np.float32)
        self.np_random = np.random.default_rng(seed)
        self.forecast_noise = forecast_noise
        self.scenario: ScenarioV2 | None = None
        self.shock_info: dict[str, Any] = {}
        self.period = 0
        self.queue: list[float] = []
        self.bus_available = 0
        self.bus_returns: list[int] = []
        self.prev_action = np.zeros(5, dtype=np.float32)

    def _forecast_slice(self, t0: int, horizon: int = 4):
        assert self.scenario is not None
        s = self.scenario
        C = s.num_corridors
        base_arr = s.metadata.get("forecast_arrivals_baseline", s.arrivals)
        base_met = s.metadata.get("forecast_metro_baseline", s.metro_capacity)
        shock_t = int(self.shock_info.get("shock_period", 99))

        f_arr: list[tuple[float, ...]] = []
        f_met: list[tuple[float, ...]] = []
        for h in range(horizon):
            t = t0 + h
            if t >= s.periods:
                break
            if h == 0:
                f_arr.append(s.arrivals[t])
                f_met.append(s.metro_capacity[t])
            else:
                # Forecast only sees true shock once t0 >= shock_t - 1 (late warning)
                src_a = s.arrivals[t] if t0 >= shock_t - 1 else base_arr[t]
                src_m = s.metro_capacity[t] if t0 >= shock_t - 1 else base_met[t]
                err = self.forecast_noise * (1.0 + 0.15 * (h - 1))
                f_arr.append(
                    tuple(max(0.0, src_a[c] * (1.0 + float(self.np_random.normal(0.0, err)))) for c in range(C))
                )
                f_met.append(
                    tuple(max(0.0, src_m[c] * (1.0 + float(self.np_random.normal(0.0, err * 0.5)))) for c in range(C))
                )
        # Early risk signal from scenario library (indicates elevated shock probability before shock hits)
        risk_sig = 1.0 if (shock_t - 3 <= t0 <= shock_t + 1) else 0.35
        return f_arr, f_met, risk_sig

    def _current_state(self) -> StateV2:
        assert self.scenario is not None
        s = self.scenario
        t = self.period
        demand = tuple(self.queue[c] + s.arrivals[t][c] for c in range(s.num_corridors))
        dispatchable = self.bus_available if t >= s.bus_response_slots else 0
        return StateV2(
            period=t,
            queue_before_arrival=tuple(self.queue),
            arrivals=s.arrivals[t],
            demand_available=demand,
            metro_capacity=s.metro_capacity[t],
            buses_available=dispatchable,
            bus_returns_schedule=tuple(self.bus_returns[t + 1 : s.periods]),
            taxi_available=s.taxi_available[t],
        )

    def reset(self, *, seed: int | None = None, options=None):
        super().reset(seed=seed)
        if seed is not None:
            self.np_random = np.random.default_rng(seed)
        self.scenario, self.shock_info = sample_shock_scenario_v2(self.np_random, "TRAIN_SHOCK")
        s = self.scenario
        self.period = 0
        self.queue = [float(x) for x in s.initial_queue]
        self.bus_available = int(s.bus_fleet)
        max_cycle = max(s.bus_cycle_slots) + s.bay_congestion_extra_cycle + 2
        self.bus_returns = [0] * (s.periods + max_cycle)
        self.prev_action = np.zeros(5, dtype=np.float32)

        state = self._current_state()
        f_arr, f_met, risk_sig = self._forecast_slice(0)
        obs = build_v2_observation(s, state, f_arr, f_met, risk_sig, self.prev_action)
        return obs, {"scenario_id": s.scenario_id}

    def step(self, action):
        assert self.scenario is not None
        s = self.scenario
        t = self.period
        C = s.num_corridors

        self.bus_available += self.bus_returns[t]
        state = self._current_state()
        guidance = guidance_from_action(action)
        req = fast_guided_allocation(s, state, guidance)

        max_b = min(state.buses_available, s.bus_bay_hard_cap)
        buses = _scale_integer_alloc(list(req.buses_dispatched), max_b)
        taxis = _scale_integer_alloc(list(req.taxi_vehicles), state.taxi_available)

        total_b = sum(buses)
        bay_congested = total_b > s.bus_bay_nominal
        eff_cap = s.bus_capacity * (0.90 if bay_congested else 1.0)
        extra_cycle = s.bay_congestion_extra_cycle if bay_congested else 0

        queue_after = [0.0] * C
        for c in range(C):
            m = min(max(0.0, float(req.metro_people[c])), s.metro_capacity[t][c], state.demand_available[c])
            rem = state.demand_available[c] - m
            bp = min(rem, buses[c] * eff_cap)
            rem -= bp
            tp = min(rem, taxis[c] * s.taxi_capacity)
            queue_after[c] = max(0.0, rem - tp)
            ret_slot = t + s.bus_cycle_slots[c] + extra_cycle
            if ret_slot < len(self.bus_returns):
                self.bus_returns[ret_slot] += buses[c]

        self.bus_available -= total_b
        step_wait = 0.5 * (sum(state.demand_available) + sum(queue_after)) * s.step_minutes
        corr_ov = sum(max(0.0, queue_after[c] - s.corridor_safety_capacity[c]) for c in range(C))
        hub_ov = max(0.0, sum(queue_after) - s.hub_safety_capacity)
        excess_b = max(0, total_b - s.bus_bay_nominal)
        step_cost = (
            sum(buses[c] * s.bus_cost[c] for c in range(C))
            + sum(taxis[c] * s.taxi_cost[c] for c in range(C))
            + excess_b * s.bay_congestion_surcharge
        )

        self.queue = queue_after
        self.prev_action = np.asarray(action, dtype=np.float32)
        self.period += 1
        terminated = self.period >= s.periods

        # Aligned multi-objective reward: wait + heavy corridor/hub overflow + cost + terminal backlog
        norm_d = max(1.0, s.total_demand)
        reward = (
            -12.0 * (step_wait / (norm_d * s.step_minutes))
            - 80.0 * ((corr_ov + hub_ov) / max(1.0, s.hub_safety_capacity))
            - 1.8 * (step_cost / 10000.0)
            - (1.2 if bay_congested else 0.0)
        )
        if terminated:
            reward -= 90.0 * (sum(queue_after) / norm_d)

        if terminated:
            obs = np.zeros(self.observation_size, dtype=np.float32)
        else:
            next_state = self._current_state()
            f_arr, f_met, risk_sig = self._forecast_slice(self.period)
            obs = build_v2_observation(s, next_state, f_arr, f_met, risk_sig, self.prev_action)

        return obs, float(reward), terminated, False, {"queue_total": sum(queue_after), "bay_congested": bay_congested}


class PpoGuidedRollingMilpPolicyV2:
    """Stage 2 Hybrid Policy: PPO outputs high-level MilpGuidance; exact Rolling MILP executes integer dispatch."""

    def __init__(
        self,
        model,
        *,
        lookahead: int = 8,
        forecast_noise: float = 0.22,
        seed: int = 42,
        use_exact_milp: bool = True,
        name: str = "情景补全+PPO引导滚动MILP",
    ):
        self.model = model
        self.lookahead = lookahead
        self.forecast_noise = forecast_noise
        self.seed = seed
        self.use_exact_milp = use_exact_milp
        self.name = name
        self.scenario: ScenarioV2 | None = None
        self.rng = np.random.default_rng(seed)
        self.prev_action = np.zeros(5, dtype=np.float32)

    def reset(self, scenario: ScenarioV2) -> None:
        self.scenario = scenario
        h = abs(hash((self.seed, scenario.scenario_id))) % (2**32)
        self.rng = np.random.default_rng(h)
        self.prev_action = np.zeros(5, dtype=np.float32)

    def _build_shock_forecast(self, state: StateV2):
        assert self.scenario is not None
        s = self.scenario
        t0 = state.period
        H = min(self.lookahead, s.periods - t0)
        C = s.num_corridors
        base_arr = s.metadata.get("forecast_arrivals_baseline", s.arrivals)
        base_met = s.metadata.get("forecast_metro_baseline", s.metro_capacity)
        shock_t = int(s.metadata.get("shock_period", 99))

        arrivals_f: list[tuple[float, ...]] = []
        metro_f: list[tuple[float, ...]] = []
        taxi_f: list[int] = []

        for h in range(H):
            t = t0 + h
            if h == 0:
                arrivals_f.append(state.arrivals)
                metro_f.append(state.metro_capacity)
                taxi_f.append(state.taxi_available)
            else:
                src_a = s.arrivals[t] if t0 >= shock_t - 1 else base_arr[t]
                src_m = s.metro_capacity[t] if t0 >= shock_t - 1 else base_met[t]
                err = self.forecast_noise * (1.0 + 0.15 * (h - 1))
                arrivals_f.append(
                    tuple(max(0.0, src_a[c] * (1.0 + float(self.rng.normal(0.0, err)))) for c in range(C))
                )
                metro_f.append(
                    tuple(max(0.0, src_m[c] * (1.0 + float(self.rng.normal(0.0, err * 0.5)))) for c in range(C))
                )
                taxi_f.append(
                    max(5, int(round(s.taxi_available[t] * (1.0 + float(self.rng.normal(0.0, err * 0.6))))))
                )

        risk_sig = 1.0 if (shock_t - 3 <= t0 <= shock_t + 1) else 0.35
        return H, arrivals_f, metro_f, taxi_f, risk_sig

    def act(self, state: StateV2) -> ActionV2:
        assert self.scenario is not None
        s = self.scenario
        t0 = state.period
        H, arrivals_f, metro_f, taxi_f, risk_sig = self._build_shock_forecast(state)
        obs = build_v2_observation(s, state, arrivals_f, metro_f, risk_sig, self.prev_action)
        raw_action, _ = self.model.predict(obs, deterministic=True)
        self.prev_action = np.asarray(raw_action, dtype=np.float32)
        guidance = guidance_from_action(raw_action)

        if not self.use_exact_milp:
            return fast_guided_allocation(s, state, guidance)

        resp_rem = max(0, s.bus_response_slots - t0)
        bus_cycles = s.bus_cycle_slots if t0 >= 1 else s.assumed_bus_cycle_slots
        bus_cap = s.bus_capacity if t0 >= 1 else s.assumed_bus_capacity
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
            corridor_safety_capacity=s.corridor_safety_capacity,
            hub_safety_capacity=s.hub_safety_capacity,
            guidance=guidance,
            time_limit=1.5,
        )
        return plan[0]
