from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np


CORRIDOR_NAMES: tuple[str, ...] = (
    "中心城区(2/10号线方向)",
    "虹桥周边/闵行青浦(17号线方向)",
    "远郊/夜间盲区(浦东/嘉定/松江)",
)

CORRIDOR_IDS: tuple[str, ...] = ("C0_CORE", "C1_NEAR", "C2_FAR")

DEFAULT_OD_SHARES: tuple[float, ...] = (0.48, 0.32, 0.20)
DEFAULT_BUS_CYCLES: tuple[int, ...] = (3, 2, 4)  # 45 / 30 / 60 min
DEFAULT_BUS_COSTS: tuple[float, ...] = (240.0, 180.0, 320.0)
DEFAULT_TAXI_COSTS: tuple[float, ...] = (55.0, 35.0, 85.0)


@dataclass(frozen=True)
class ScenarioV2:
    """Multi-corridor Hongqiao emergency evacuation scenario (4-hour horizon, 15-min slots).

    Includes directional OD queues, corridor-specific metro/bus turnaround/cost,
    boarding bay congestion threshold, and hidden vs observable dynamic indicators
    to evaluate scenario-library indicator completion (RQ1/RQ2) and rolling hybrid control (RQ3).
    """

    scenario_id: str
    label: str
    step_minutes: int  # 15 min
    periods: int  # 16 periods = 4 hours
    num_corridors: int  # 3 corridors

    # Demand per corridor
    initial_queue: tuple[float, ...]  # shape (C,)
    arrivals: tuple[tuple[float, ...], ...]  # shape (T, C)

    # Supply
    metro_capacity: tuple[tuple[float, ...], ...]  # shape (T, C)
    bus_fleet: int
    bus_response_slots: int
    bus_cycle_slots: tuple[int, ...]  # base turnaround slots per corridor (C,)
    bus_capacity: float  # effective passengers per bus (affected by luggage/priority factor)
    bus_cost: tuple[float, ...]  # cost per dispatch per corridor (C,)
    bus_bay_nominal: int  # max buses/slot before boarding bay congestion kicks in
    bus_bay_hard_cap: int  # absolute physical bay limit per slot
    bay_congestion_extra_cycle: int  # extra turnaround slot when dispatched > bus_bay_nominal
    bay_congestion_surcharge: float  # extra operational cost per congested bus

    taxi_available: tuple[int, ...]  # total taxis available per period (T,)
    taxi_capacity: float
    taxi_cost: tuple[float, ...]  # per corridor (C,)

    # Safety capacities
    corridor_safety_capacity: tuple[float, ...]  # per corridor (C,)
    hub_safety_capacity: float

    # Metadata for blind-spot vs scenario-completion ablation
    assumed_od_shares: tuple[float, ...] = DEFAULT_OD_SHARES
    assumed_bus_cycle_slots: tuple[int, ...] = DEFAULT_BUS_CYCLES
    assumed_bus_capacity: float = 50.0
    assumed_metro_capacity: tuple[tuple[float, ...], ...] | None = None
    assumed_corridor_safety_capacity: tuple[float, ...] | None = None
    event_tags: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def total_demand(self) -> float:
        return float(sum(self.initial_queue) + sum(sum(row) for row in self.arrivals))

    @property
    def corridor_total_demand(self) -> tuple[float, ...]:
        totals = list(self.initial_queue)
        for row in self.arrivals:
            for c in range(self.num_corridors):
                totals[c] += row[c]
        return tuple(float(v) for v in totals)

    def validate(self) -> None:
        C, T = self.num_corridors, self.periods
        if self.step_minutes <= 0 or T <= 0 or C <= 0:
            raise ValueError("step_minutes, periods, and num_corridors must be positive")
        if len(self.initial_queue) != C:
            raise ValueError("initial_queue length must match num_corridors")
        if len(self.arrivals) != T or any(len(r) != C for r in self.arrivals):
            raise ValueError("arrivals shape must be (periods, num_corridors)")
        if len(self.metro_capacity) != T or any(len(r) != C for r in self.metro_capacity):
            raise ValueError("metro_capacity shape must be (periods, num_corridors)")
        if len(self.bus_cycle_slots) != C or any(v <= 0 for v in self.bus_cycle_slots):
            raise ValueError("bus_cycle_slots must be positive and length C")
        if len(self.bus_cost) != C or len(self.taxi_cost) != C:
            raise ValueError("bus_cost and taxi_cost length must match C")
        if len(self.taxi_available) != T:
            raise ValueError("taxi_available length must match T")
        if len(self.corridor_safety_capacity) != C:
            raise ValueError("corridor_safety_capacity length must match C")
        if self.bus_fleet < 0 or self.bus_capacity <= 0 or self.taxi_capacity <= 0:
            raise ValueError("invalid fleet or vehicle capacities")
        if self.bus_bay_nominal <= 0 or self.bus_bay_hard_cap < self.bus_bay_nominal:
            raise ValueError("invalid bus bay caps")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _arrival_wave_weights(rng: np.random.Generator, periods: int, wave_type: str) -> np.ndarray:
    t = np.arange(periods, dtype=float)
    if wave_type == "front_loaded":
        w = np.exp(-0.28 * t) + 0.12
    elif wave_type == "double_surge":
        # Initial late-night arrival + secondary delayed rail cluster around period 7-9
        peak1 = np.exp(-0.5 * ((t - 1.5) / 1.8) ** 2)
        peak2 = 1.35 * np.exp(-0.5 * ((t - 8.0) / 1.9) ** 2)
        w = peak1 + peak2 + 0.08
    elif wave_type == "late_surge":
        w = 0.25 + 1.5 * np.exp(-0.5 * ((t - 7.0) / 2.6) ** 2)
    else:  # sustained
        w = np.where(t < 11, 1.0, 0.35)
    w = w * rng.uniform(0.85, 1.15, size=periods)
    return w / w.sum()


def sample_v2_scenario(
    rng: np.random.Generator,
    scenario_id: str = "V2_SYN",
    profile: str | None = None,
) -> ScenarioV2:
    """Sample a realistic multi-corridor Hongqiao disruption scenario with hidden event risks."""
    periods = 16
    step_minutes = 15
    C = 3

    profiles = (
        "double_surge_metro_cutoff",
        "snow_road_congestion",
        "od_far_suburb_surge",
        "holding_zone_closure",
        "mixed_compound_disruption",
    )
    if profile is None:
        profile = str(rng.choice(profiles))

    # 1. Total demand (calibrated to Hongqiao late-night large-scale delay: 6k ~ 15k total passengers over 4h)
    total_init = float(rng.integers(2400, 5601))
    total_arr = float(rng.integers(4800, 10501))

    # 2. True OD split (may deviate substantially from historical average [0.48, 0.32, 0.20])
    if profile == "od_far_suburb_surge":
        od = np.array([rng.uniform(0.28, 0.36), rng.uniform(0.24, 0.30), rng.uniform(0.36, 0.46)])
        od = od / od.sum()
    elif profile == "mixed_compound_disruption":
        od = np.array([rng.uniform(0.32, 0.44), rng.uniform(0.22, 0.32), rng.uniform(0.28, 0.42)])
        od = od / od.sum()
    else:
        od = np.array(DEFAULT_OD_SHARES) + rng.normal(0.0, 0.05, size=C)
        od = np.clip(od, 0.12, 0.65)
        od = od / od.sum()

    wave_type = {
        "double_surge_metro_cutoff": "double_surge",
        "snow_road_congestion": "sustained",
        "od_far_suburb_surge": "double_surge",
        "holding_zone_closure": "late_surge",
        "mixed_compound_disruption": "double_surge",
    }[profile]
    wave = _arrival_wave_weights(rng, periods, wave_type)

    initial_queue = tuple(float(round(total_init * od[c])) for c in range(C))
    arrivals_list: list[tuple[float, ...]] = []
    for t in range(periods):
        # Slight time-varying OD drift (late-night arrivals skew slightly more toward C2 far suburb)
        drift = np.array([-0.004 * t, -0.002 * t, 0.006 * t])
        od_t = np.clip(od + drift, 0.10, 0.70)
        od_t = od_t / od_t.sum()
        arr_t = total_arr * wave[t] * od_t
        arrivals_list.append(tuple(float(round(x)) for x in arr_t))

    # 3. Metro capacity per corridor:
    # Nominal assumption: Lines 2/10 (C0) ~750/slot, Line 17 (C1) ~450/slot, C2 transfer ~180/slot until period 6, then extension at 55%.
    assumed_metro: list[tuple[float, ...]] = []
    true_metro: list[tuple[float, ...]] = []
    cutoff_t = int(rng.integers(4, 8))  # 23:00 - 00:00 normal last-train window
    extension_granted = (
        False if profile == "double_surge_metro_cutoff"
        else bool(rng.random() < 0.55)
    )
    resume_t = int(rng.integers(12, 15)) if not extension_granted else cutoff_t
    c0_base = float(rng.integers(650, 900))
    c1_base = float(rng.integers(380, 560))
    c2_base = float(rng.integers(120, 220))

    for t in range(periods):
        # Assumed (optimistic fixed-indicator baseline): steady operation with mild late decay
        if t < 6:
            assumed_metro.append((c0_base, c1_base, c2_base))
        else:
            assumed_metro.append((round(c0_base * 0.65), round(c1_base * 0.55), round(c2_base * 0.35)))

        # True metro capacity
        if t < cutoff_t:
            m0, m1, m2 = c0_base, c1_base, c2_base
        elif extension_granted:
            # Extension runs C0 and C1 at reduced frequency, but C2 downstream transfer shuts down
            m0 = round(c0_base * rng.uniform(0.45, 0.65))
            m1 = round(c1_base * rng.uniform(0.35, 0.55))
            m2 = 0.0
        else:
            # Hard metro cutoff until emergency resumption (or end of window)
            if t < resume_t:
                m0, m1, m2 = 0.0, 0.0, 0.0
            else:
                m0 = round(c0_base * 0.45)
                m1 = round(c1_base * 0.35)
                m2 = 0.0
        true_metro.append((float(m0), float(m1), float(m2)))

    # 4. Bus fleet, corridor turnaround cycles, and boarding efficiency
    bus_fleet = int(rng.integers(32, 48))
    bus_response_slots = int(rng.integers(1, 3))
    if profile in ("snow_road_congestion", "mixed_compound_disruption"):
        # Road ice / waterlogging selectively slows C0 and C2
        bus_cycles = (
            int(DEFAULT_BUS_CYCLES[0] + rng.integers(1, 3)),
            int(DEFAULT_BUS_CYCLES[1] + rng.integers(0, 2)),
            int(DEFAULT_BUS_CYCLES[2] + rng.integers(1, 3)),
        )
        bus_cap = float(rng.integers(36, 44))  # luggage + winter gear derating
    else:
        bus_cycles = (
            int(DEFAULT_BUS_CYCLES[0] + rng.integers(0, 2)),
            int(DEFAULT_BUS_CYCLES[1]),
            int(DEFAULT_BUS_CYCLES[2] + rng.integers(0, 2)),
        )
        bus_cap = float(rng.integers(42, 51))

    # Boarding bay throughput
    bus_bay_nominal = int(rng.integers(11, 15))
    bus_bay_hard_cap = bus_bay_nominal + 6

    # 5. Taxi supply
    taxi_base = float(rng.integers(55, 105))
    if profile == "snow_road_congestion":
        taxi_base *= 0.68
    taxi_available = tuple(
        int(max(12, round(taxi_base * (1.0 - 0.03 * t) * rng.uniform(0.88, 1.12))))
        for t in range(periods)
    )

    # 6. Safety capacities (hub + corridor zones)
    nom_corr_safety = (2600.0, 1900.0, 1500.0)
    if profile in ("holding_zone_closure", "mixed_compound_disruption"):
        closed_corr = int(rng.choice([0, 2]))
        true_corr_safety = list(nom_corr_safety)
        true_corr_safety[closed_corr] = round(true_corr_safety[closed_corr] * rng.uniform(0.55, 0.72))
        corridor_safety = tuple(float(v) for v in true_corr_safety)
    else:
        corridor_safety = tuple(
            float(round(v * rng.uniform(0.88, 1.05))) for v in nom_corr_safety
        )
    hub_safety = float(round(sum(corridor_safety) * 0.90))

    tags = (
        profile,
        wave_type,
        "metro_ext_yes" if extension_granted else "metro_ext_no",
    )

    scenario = ScenarioV2(
        scenario_id=scenario_id,
        label=f"虹桥多通道情景-{profile}",
        step_minutes=step_minutes,
        periods=periods,
        num_corridors=C,
        initial_queue=initial_queue,
        arrivals=tuple(arrivals_list),
        metro_capacity=tuple(true_metro),
        bus_fleet=bus_fleet,
        bus_response_slots=bus_response_slots,
        bus_cycle_slots=bus_cycles,
        bus_capacity=bus_cap,
        bus_cost=DEFAULT_BUS_COSTS,
        bus_bay_nominal=bus_bay_nominal,
        bus_bay_hard_cap=bus_bay_hard_cap,
        bay_congestion_extra_cycle=1,
        bay_congestion_surcharge=90.0,
        taxi_available=taxi_available,
        taxi_capacity=3.0,
        taxi_cost=DEFAULT_TAXI_COSTS,
        corridor_safety_capacity=corridor_safety,
        hub_safety_capacity=hub_safety,
        assumed_od_shares=DEFAULT_OD_SHARES,
        assumed_bus_cycle_slots=DEFAULT_BUS_CYCLES,
        assumed_bus_capacity=50.0,
        assumed_metro_capacity=tuple(assumed_metro),
        assumed_corridor_safety_capacity=nom_corr_safety,
        event_tags=tags,
        metadata={
            "profile": profile,
            "wave_type": wave_type,
            "true_od_shares": [round(float(x), 3) for x in od],
            "cutoff_period": cutoff_t,
            "extension_granted": extension_granted,
        },
    )
    scenario.validate()
    return scenario


def built_in_v2_scenarios() -> list[ScenarioV2]:
    """Deterministic representative benchmark scenarios for unit tests and case studies."""
    profiles = [
        ("V2_S1_CUTOFF", "double_surge_metro_cutoff"),
        ("V2_S2_SNOW", "snow_road_congestion"),
        ("V2_S3_ODSURGE", "od_far_suburb_surge"),
        ("V2_S4_CLOSURE", "holding_zone_closure"),
        ("V2_S5_COMPOUND", "mixed_compound_disruption"),
    ]
    out: list[ScenarioV2] = []
    for idx, (sid, prof) in enumerate(profiles):
        rng = np.random.default_rng(20261129 + idx * 101)
        out.append(sample_v2_scenario(rng, scenario_id=sid, profile=prof))
    return out
