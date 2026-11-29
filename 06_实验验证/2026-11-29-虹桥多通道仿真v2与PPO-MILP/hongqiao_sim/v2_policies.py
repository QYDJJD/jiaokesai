from __future__ import annotations

import math

from .v2_scenario import ScenarioV2
from .v2_simulator import ActionV2, StateV2


class FixedPlanPolicyV2:
    """Static emergency plan: uses default historical OD shares and fixed mode targets."""

    name = "固定预案"

    def __init__(self, metro_share: float = 0.65, bus_target_share: float = 0.35):
        self.metro_share = metro_share
        self.bus_target_share = bus_target_share
        self.scenario: ScenarioV2 | None = None

    def reset(self, scenario: ScenarioV2) -> None:
        self.scenario = scenario

    def act(self, state: StateV2) -> ActionV2:
        assert self.scenario is not None
        s = self.scenario
        C = s.num_corridors
        shares = s.assumed_od_shares

        metro = [
            min(state.metro_capacity[c], state.demand_available[c] * self.metro_share)
            for c in range(C)
        ]
        # Fixed plan dispatches buses based on static OD shares and assumed nominal bus capacity (50)
        total_demand = sum(state.demand_available)
        desired_total_buses = min(
            state.buses_available,
            s.bus_bay_hard_cap,
            math.ceil(total_demand * self.bus_target_share / s.assumed_bus_capacity),
        )
        buses = [int(round(desired_total_buses * shares[c])) for c in range(C)]
        while sum(buses) > desired_total_buses:
            idx = max(range(C), key=lambda i: buses[i])
            buses[idx] -= 1
        while sum(buses) < desired_total_buses:
            idx = max(range(C), key=lambda i: shares[i] * desired_total_buses - buses[i])
            buses[idx] += 1

        # Remaining demand served by taxis allocated by static OD shares
        taxis = [0] * C
        remaining_taxis = state.taxi_available
        for c in range(C):
            rem = max(0.0, state.demand_available[c] - metro[c] - buses[c] * s.assumed_bus_capacity)
            quota = int(round(state.taxi_available * shares[c]))
            taxis[c] = min(remaining_taxis, quota, math.ceil(rem / s.taxi_capacity))
            remaining_taxis -= taxis[c]

        return ActionV2(
            metro_people=tuple(metro),
            buses_dispatched=tuple(buses),
            taxi_vehicles=tuple(taxis),
        )


class GreedyPolicyV2:
    """Myopic greedy rule: fills metro, then dumps all available buses & taxis proportionally to current residual queues."""

    name = "贪心规则"

    def __init__(self):
        self.scenario: ScenarioV2 | None = None

    def reset(self, scenario: ScenarioV2) -> None:
        self.scenario = scenario

    def act(self, state: StateV2) -> ActionV2:
        assert self.scenario is not None
        s = self.scenario
        C = s.num_corridors

        metro = [min(state.demand_available[c], state.metro_capacity[c]) for c in range(C)]
        residual = [max(0.0, state.demand_available[c] - metro[c]) for c in range(C)]

        # Myopic: uses ALL available buses up to hard bay cap (ignoring bay congestion & turnaround cycles)
        bus_budget = min(state.buses_available, s.bus_bay_hard_cap)
        buses = [0] * C
        total_res = sum(residual)
        if total_res > 0 and bus_budget > 0:
            needed = [math.ceil(residual[c] / s.assumed_bus_capacity) for c in range(C)]
            if sum(needed) <= bus_budget:
                buses = needed
            else:
                raw = [bus_budget * (residual[c] / total_res) for c in range(C)]
                buses = [int(math.floor(x)) for x in raw]
                rem_b = bus_budget - sum(buses)
                order = sorted(range(C), key=lambda i: raw[i] - buses[i], reverse=True)
                for i in order[:rem_b]:
                    buses[i] += 1

        # Update residual (using assumed nominal bus cap as greedy doesn't model congestion derating)
        rem_after_bus = [
            max(0.0, residual[c] - buses[c] * s.assumed_bus_capacity) for c in range(C)
        ]
        taxi_budget = state.taxi_available
        taxis = [0] * C
        total_rem_t = sum(rem_after_bus)
        if total_rem_t > 0 and taxi_budget > 0:
            needed_t = [math.ceil(rem_after_bus[c] / s.taxi_capacity) for c in range(C)]
            if sum(needed_t) <= taxi_budget:
                taxis = needed_t
            else:
                raw_t = [taxi_budget * (rem_after_bus[c] / total_rem_t) for c in range(C)]
                taxis = [int(math.floor(x)) for x in raw_t]
                rem_t = taxi_budget - sum(taxis)
                order = sorted(range(C), key=lambda i: raw_t[i] - taxis[i], reverse=True)
                for i in order[:rem_t]:
                    taxis[i] += 1

        return ActionV2(
            metro_people=tuple(metro),
            buses_dispatched=tuple(buses),
            taxi_vehicles=tuple(taxis),
        )
