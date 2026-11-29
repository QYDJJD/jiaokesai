from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Protocol

from .v2_scenario import ScenarioV2


@dataclass(frozen=True)
class StateV2:
    period: int
    queue_before_arrival: tuple[float, ...]  # (C,)
    arrivals: tuple[float, ...]  # (C,)
    demand_available: tuple[float, ...]  # (C,)
    metro_capacity: tuple[float, ...]  # (C,)
    buses_available: int
    bus_returns_schedule: tuple[int, ...]  # remaining return counts for future periods
    taxi_available: int


@dataclass(frozen=True)
class ActionV2:
    metro_people: tuple[float, ...]  # (C,)
    buses_dispatched: tuple[int, ...]  # (C,)
    taxi_vehicles: tuple[int, ...]  # (C,)


@dataclass
class PeriodRecordV2:
    period: int
    minute_start: int
    arrivals: tuple[float, ...]
    queue_before_service: tuple[float, ...]
    metro_people: tuple[float, ...]
    buses_dispatched: tuple[int, ...]
    bus_people: tuple[float, ...]
    taxi_vehicles: tuple[int, ...]
    taxi_people: tuple[float, ...]
    served_people: tuple[float, ...]
    queue_after_service: tuple[float, ...]
    buses_available_after_dispatch: int
    bay_congested: bool
    corridor_post_overflow: tuple[float, ...]
    hub_post_overflow: float
    step_cost: float


class PolicyV2(Protocol):
    name: str

    def reset(self, scenario: ScenarioV2) -> None: ...

    def act(self, state: StateV2) -> ActionV2: ...


@dataclass
class SimulationResultV2:
    scenario_id: str
    scenario_label: str
    policy: str
    total_demand: float
    served_people: float
    remaining_people: float
    clearance_minutes_95: int | None
    total_wait_person_minutes: float
    mean_wait_minutes: float
    peak_hub_queue: float
    hub_post_overflow_person_minutes: float
    corridor_post_overflow_person_minutes: float
    total_post_overflow_person_minutes: float
    bus_dispatches: int
    taxi_dispatches: int
    congested_periods: int
    resource_cost: float
    feasible: bool
    records: list[PeriodRecordV2]

    def summary(self) -> dict[str, float | str | int | None | bool]:
        data = asdict(self)
        data.pop("records")
        return data


class EvacuationSimulatorV2:
    """Multi-corridor evacuation simulator with bay congestion and trapezoidal wait accounting."""

    def __init__(self, scenario: ScenarioV2):
        scenario.validate()
        self.scenario = scenario

    def run(self, policy: PolicyV2) -> SimulationResultV2:
        s = self.scenario
        C, T = s.num_corridors, s.periods
        policy.reset(s)

        queue = list(float(x) for x in s.initial_queue)
        bus_available = int(s.bus_fleet)
        max_cycle = max(s.bus_cycle_slots) + s.bay_congestion_extra_cycle + 2
        bus_returns = [0] * (T + max_cycle)

        served_total = 0.0
        total_wait = 0.0
        hub_overflow_area = 0.0
        corridor_overflow_area = 0.0
        peak_hub_queue = sum(queue)
        total_cost = 0.0
        bus_dispatches_total = 0
        taxi_dispatches_total = 0
        congested_periods = 0
        clearance_95: int | None = None
        feasible = True
        records: list[PeriodRecordV2] = []

        for t in range(T):
            bus_available += bus_returns[t]
            arrivals = s.arrivals[t]
            demand = [queue[c] + arrivals[c] for c in range(C)]
            peak_hub_queue = max(peak_hub_queue, sum(demand))

            dispatchable_buses = bus_available if t >= s.bus_response_slots else 0
            future_returns = tuple(bus_returns[t + 1 : T])
            state = StateV2(
                period=t,
                queue_before_arrival=tuple(queue),
                arrivals=arrivals,
                demand_available=tuple(demand),
                metro_capacity=s.metro_capacity[t],
                buses_available=dispatchable_buses,
                bus_returns_schedule=future_returns,
                taxi_available=s.taxi_available[t],
            )
            req = policy.act(state)

            if (
                len(req.metro_people) != C
                or len(req.buses_dispatched) != C
                or len(req.taxi_vehicles) != C
            ):
                raise ValueError("ActionV2 vector lengths must equal num_corridors")

            if any(b < 0 for b in req.buses_dispatched) or any(tx < 0 for tx in req.taxi_vehicles):
                feasible = False

            # Enforce physical bus fleet and hard boarding bay limit
            raw_buses = [max(0, int(b)) for b in req.buses_dispatched]
            max_buses_now = min(dispatchable_buses, s.bus_bay_hard_cap)
            buses = _scale_integer_alloc(raw_buses, max_buses_now)

            # Enforce taxi availability
            raw_taxis = [max(0, int(tx)) for tx in req.taxi_vehicles]
            taxis = _scale_integer_alloc(raw_taxis, s.taxi_available[t])

            total_buses_t = sum(buses)
            bay_congested = total_buses_t > s.bus_bay_nominal
            if bay_congested:
                congested_periods += 1

            # Congestion slightly reduces boarding efficiency & adds +1 turnaround slot
            effective_bus_cap = s.bus_capacity * (0.90 if bay_congested else 1.0)
            extra_cycle = s.bay_congestion_extra_cycle if bay_congested else 0

            metro_served = [0.0] * C
            bus_served = [0.0] * C
            taxi_served = [0.0] * C
            served_c = [0.0] * C
            queue_after = [0.0] * C

            for c in range(C):
                m = min(max(0.0, float(req.metro_people[c])), s.metro_capacity[t][c], demand[c])
                rem = demand[c] - m
                bp = min(rem, buses[c] * effective_bus_cap)
                rem -= bp
                tp = min(rem, taxis[c] * s.taxi_capacity)
                rem = max(0.0, rem - tp)
                metro_served[c] = m
                bus_served[c] = bp
                taxi_served[c] = tp
                served_c[c] = m + bp + tp
                queue_after[c] = rem

                ret_slot = t + s.bus_cycle_slots[c] + extra_cycle
                if ret_slot < len(bus_returns):
                    bus_returns[ret_slot] += buses[c]

            bus_available -= total_buses_t
            bus_dispatches_total += total_buses_t
            taxi_dispatches_total += sum(taxis)

            # Trapezoidal waiting time: reflects immediate benefit of serving passengers in period t
            step_wait = 0.5 * (sum(demand) + sum(queue_after)) * s.step_minutes
            total_wait += step_wait

            # Post-service safety overflow (corridor-level and hub-level)
            corr_ov = tuple(
                max(0.0, queue_after[c] - s.corridor_safety_capacity[c]) for c in range(C)
            )
            hub_ov = max(0.0, sum(queue_after) - s.hub_safety_capacity)
            corridor_overflow_area += sum(corr_ov) * s.step_minutes
            hub_overflow_area += hub_ov * s.step_minutes

            # Operational cost + bay congestion surcharge
            excess_buses = max(0, total_buses_t - s.bus_bay_nominal)
            step_cost = (
                sum(buses[c] * s.bus_cost[c] for c in range(C))
                + sum(taxis[c] * s.taxi_cost[c] for c in range(C))
                + excess_buses * s.bay_congestion_surcharge
            )
            total_cost += step_cost

            served_total += sum(served_c)
            queue = queue_after

            if clearance_95 is None and served_total >= 0.95 * s.total_demand:
                clearance_95 = (t + 1) * s.step_minutes

            records.append(
                PeriodRecordV2(
                    period=t,
                    minute_start=t * s.step_minutes,
                    arrivals=arrivals,
                    queue_before_service=tuple(demand),
                    metro_people=tuple(metro_served),
                    buses_dispatched=tuple(buses),
                    bus_people=tuple(bus_served),
                    taxi_vehicles=tuple(taxis),
                    taxi_people=tuple(taxi_served),
                    served_people=tuple(served_c),
                    queue_after_service=tuple(queue_after),
                    buses_available_after_dispatch=bus_available,
                    bay_congested=bay_congested,
                    corridor_post_overflow=corr_ov,
                    hub_post_overflow=hub_ov,
                    step_cost=step_cost,
                )
            )

        remaining_total = sum(queue)
        if abs(s.total_demand - served_total - remaining_total) > 1e-5:
            raise AssertionError("v2 passenger conservation failed")

        mean_wait = total_wait / s.total_demand if s.total_demand > 0 else 0.0
        return SimulationResultV2(
            scenario_id=s.scenario_id,
            scenario_label=s.label,
            policy=policy.name,
            total_demand=s.total_demand,
            served_people=served_total,
            remaining_people=remaining_total,
            clearance_minutes_95=clearance_95,
            total_wait_person_minutes=total_wait,
            mean_wait_minutes=mean_wait,
            peak_hub_queue=peak_hub_queue,
            hub_post_overflow_person_minutes=hub_overflow_area,
            corridor_post_overflow_person_minutes=corridor_overflow_area,
            total_post_overflow_person_minutes=hub_overflow_area + corridor_overflow_area,
            bus_dispatches=bus_dispatches_total,
            taxi_dispatches=taxi_dispatches_total,
            congested_periods=congested_periods,
            resource_cost=total_cost,
            feasible=feasible,
            records=records,
        )


def _scale_integer_alloc(values: list[int], cap: int) -> list[int]:
    """Scale non-negative integer allocation down proportionally if sum exceeds cap."""
    total = sum(values)
    if total <= cap:
        return values
    if cap <= 0:
        return [0] * len(values)
    ratio = cap / total
    scaled = [int(v * ratio) for v in values]
    remainder = cap - sum(scaled)
    # Assign remaining units to corridors with largest fractional parts
    order = sorted(
        range(len(values)),
        key=lambda i: (values[i] * ratio - scaled[i], values[i]),
        reverse=True,
    )
    for i in order[:remainder]:
        scaled[i] += 1
    return scaled
