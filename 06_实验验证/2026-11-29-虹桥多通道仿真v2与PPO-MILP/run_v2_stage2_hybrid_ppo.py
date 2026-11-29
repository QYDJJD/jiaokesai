from __future__ import annotations

import csv
import json
from pathlib import Path
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from stable_baselines3 import PPO
from stable_baselines3.common.vec_env import DummyVecEnv

from hongqiao_sim.v2_hybrid_rl import (
    HybridV2GuidanceEnv,
    PpoGuidedRollingMilpPolicyV2,
    sample_shock_scenario_v2,
)
from hongqiao_sim.v2_milp import MilpGuidance, OracleMilpPolicyV2, RollingMilpPolicyV2, solve_horizon_milp
from hongqiao_sim.v2_policies import FixedPlanPolicyV2, GreedyPolicyV2
from hongqiao_sim.v2_scenario import ScenarioV2
from hongqiao_sim.v2_simulator import ActionV2, EvacuationSimulatorV2, SimulationResultV2, StateV2


PROFILES = (
    "double_surge_metro_cutoff",
    "snow_road_congestion",
    "od_far_suburb_surge",
    "holding_zone_closure",
    "mixed_compound_disruption",
)


def configure_chinese_font() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


class ShockAwareRollingMilpPolicyV2:
    """Point-forecast Rolling MILP facing the exact same late-warning shock forecast as PPO."""

    def __init__(
        self,
        *,
        lookahead: int = 8,
        forecast_noise: float = 0.22,
        seed: int = 42,
        guidance: MilpGuidance = MilpGuidance(),
        name: str = "情景补全+滚动MILP",
    ):
        self.lookahead = lookahead
        self.forecast_noise = forecast_noise
        self.seed = seed
        self.guidance = guidance
        self.name = name
        self.scenario: ScenarioV2 | None = None
        self.rng = np.random.default_rng(seed)

    def reset(self, scenario: ScenarioV2) -> None:
        self.scenario = scenario
        h = abs(hash((self.seed, scenario.scenario_id))) % (2**32)
        self.rng = np.random.default_rng(h)

    def act(self, state: StateV2) -> ActionV2:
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

        resp_rem = max(0, s.bus_response_slots - t0)
        bus_cycles = s.bus_cycle_slots if t0 >= 1 else s.assumed_bus_cycle_slots
        bus_cap = s.bus_capacity if t0 >= 1 else s.assumed_bus_capacity
        plan = solve_horizon_milp(
            num_corridors=C,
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
            guidance=self.guidance,
            time_limit=1.5,
        )
        return plan[0]


def sample_shock_set(n_per_profile: int, seed: int, prefix: str) -> list[ScenarioV2]:
    rng = np.random.default_rng(seed)
    out: list[ScenarioV2] = []
    idx = 0
    for prof in PROFILES:
        for k in range(n_per_profile):
            idx += 1
            s, _ = sample_shock_scenario_v2(rng, scenario_id=f"{prefix}_{idx:02d}_{prof[:4].upper()}", profile=prof)
            out.append(s)
    return out


def summarize(results: list[SimulationResultV2]) -> dict[str, float]:
    return {
        "n": len(results),
        "mean_wait_minutes": float(np.mean([r.mean_wait_minutes for r in results])),
        "remaining_people": float(np.mean([r.remaining_people for r in results])),
        "total_post_overflow_person_hours": float(
            np.mean([r.total_post_overflow_person_minutes / 60.0 for r in results])
        ),
        "congested_periods": float(np.mean([r.congested_periods for r in results])),
        "resource_cost": float(np.mean([r.resource_cost for r in results])),
    }


def composite_score(m: dict[str, float]) -> float:
    return (
        m["mean_wait_minutes"]
        + 0.35 * m["total_post_overflow_person_hours"]
        + 0.02 * m["remaining_people"]
        + 0.00015 * m["resource_cost"]
    )


def plot_stage2_comparison(summary_map: dict[str, dict[str, float]], out_path: Path) -> None:
    configure_chinese_font()
    names = list(summary_map.keys())
    labels = [
        n.replace("仅固定指标+滚动MILP", "仅固定指标\n+滚动MILP")
        .replace("情景补全+PPO引导滚动MILP", "情景补全+PPO\n引导滚动MILP")
        .replace("情景补全+滚动MILP", "情景补全\n+滚动MILP")
        .replace("全知MILP(上界)", "全知MILP\n(上界)")
        for n in names
    ]
    colors = ["#94a3b8", "#f59e0b", "#60a5fa", "#14b8a6", "#e11d48", "#6366f1"]
    fig, axes = plt.subplots(2, 2, figsize=(13, 8.2), dpi=160)
    metrics = [
        ("mean_wait_minutes", "平均等待时间 (分钟)"),
        ("total_post_overflow_person_hours", "处置后安全超容 (人·小时)"),
        ("congested_periods", "场站拥堵时段数 (次)"),
        ("resource_cost", "综合资源调用成本 (元)"),
    ]
    for ax, (key, title) in zip(axes.flat, metrics):
        vals = [summary_map[n][key] for n in names]
        bars = ax.bar(labels, vals, color=colors[: len(names)], width=0.58, edgecolor="#1e293b", linewidth=0.6)
        ax.set_title(f"{title} (↓越低越好)", fontsize=11, fontweight="bold")
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)
        ymax = max(vals) * 1.18 if max(vals) > 0 else 1.0
        ax.set_ylim(0, ymax)
        for bar, v in zip(bars, vals):
            fmt = f"{v:,.0f}" if key == "resource_cost" else f"{v:.2f}" if key == "congested_periods" else f"{v:.1f}"
            ax.text(bar.get_x() + bar.get_width() / 2, v + ymax * 0.02, fmt, ha="center", va="bottom", fontsize=9, fontweight="bold")
    fig.suptitle("高不确定性突发冲击情景（60组）：PPO引导滚动MILP与各基线对比（第二阶段）", fontsize=13.5, fontweight="bold", y=0.98)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def plot_pareto_frontier(pareto_points: list[dict[str, float]], hybrid_point: dict[str, float], out_path: Path) -> None:
    configure_chinese_font()
    fig, ax = plt.subplots(figsize=(8.2, 5.4), dpi=160)
    costs = [p["resource_cost"] for p in pareto_points]
    waits = [p["mean_wait_minutes"] for p in pareto_points]
    ovs = [p["total_post_overflow_person_hours"] for p in pareto_points]

    sc = ax.scatter(costs, waits, c=ovs, cmap="YlOrRd", s=110, edgecolors="#0f172a", zorder=4, label="滚动MILP权重扫描(Pareto前沿)")
    ax.plot(costs, waits, color="#64748b", linestyle="--", linewidth=1.4, zorder=3)
    for p in pareto_points:
        ax.annotate(
            f"w={p['cost_weight_scale']}",
            (p["resource_cost"], p["mean_wait_minutes"]),
            textcoords="offset points",
            xytext=(6, 5),
            fontsize=8.5,
        )

    ax.scatter(
        [hybrid_point["resource_cost"]],
        [hybrid_point["mean_wait_minutes"]],
        color="#e11d48",
        marker="*",
        s=260,
        edgecolors="#0f172a",
        zorder=6,
        label=f"PPO引导滚动MILP (超容={hybrid_point['total_post_overflow_person_hours']:.1f}人时)",
    )
    cbar = fig.colorbar(sc, ax=ax)
    cbar.set_label("处置后安全超容 (人·小时)")
    ax.set_xlabel("综合资源调用成本 (元)")
    ax.set_ylabel("平均等待时间 (分钟)")
    ax.set_title("高不确定性冲击情景：等待时间—资源成本—安全超容 Pareto 前沿分析", fontsize=11.5, fontweight="bold")
    ax.grid(alpha=0.35, linestyle="--")
    ax.legend(loc="upper right", frameon=True)
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    t0 = time.perf_counter()
    root = Path(__file__).resolve().parent
    out_dir = root / "outputs" / "v2_stage2"
    model_dir = root / "models" / "v2_hybrid_ppo"
    out_dir.mkdir(parents=True, exist_ok=True)
    model_dir.mkdir(parents=True, exist_ok=True)

    # 1. Multi-seed PPO training (3 seeds x 120k steps on fast inner allocator)
    seeds = [101, 202, 303]
    train_steps = 120_000
    val_scenarios = sample_shock_set(n_per_profile=4, seed=20261201, prefix="VAL")  # 20 scenarios
    test_scenarios = sample_shock_set(n_per_profile=12, seed=20261299, prefix="TEST")  # 60 scenarios

    seed_records = []
    best_model = None
    best_seed = None
    best_val_score = float("inf")

    for seed in seeds:
        ts = time.perf_counter()
        vec_env = DummyVecEnv([lambda s=seed, i=i: HybridV2GuidanceEnv(seed=s + i * 17) for i in range(4)])
        model = PPO(
            "MlpPolicy",
            vec_env,
            seed=seed,
            learning_rate=3e-4,
            n_steps=512,
            batch_size=128,
            n_epochs=8,
            gamma=0.98,
            gae_lambda=0.95,
            clip_range=0.2,
            ent_coef=0.01,
            policy_kwargs={"net_arch": [128, 128]},
            device="cpu",
            verbose=0,
        )
        model.learn(total_timesteps=train_steps)
        save_path = model_dir / f"ppo_v2_guidance_seed_{seed}"
        model.save(str(save_path))
        vec_env.close()

        # Quick validation with fast projection
        val_res = [
            EvacuationSimulatorV2(s).run(
                PpoGuidedRollingMilpPolicyV2(model, seed=seed, use_exact_milp=False)
            )
            for s in val_scenarios
        ]
        val_sum = summarize(val_res)
        val_sc = composite_score(val_sum)
        seed_records.append(
            {
                "seed": seed,
                "train_steps": train_steps,
                "train_seconds": round(time.perf_counter() - ts, 1),
                "val_summary": val_sum,
                "val_composite_score": round(val_sc, 4),
            }
        )
        print(
            f"[Seed {seed}] trained {train_steps} steps in {seed_records[-1]['train_seconds']}s | "
            f"val wait={val_sum['mean_wait_minutes']:.2f}, ov={val_sum['total_post_overflow_person_hours']:.1f}, "
            f"cost={val_sum['resource_cost']:.0f}, score={val_sc:.2f}"
        )
        if val_sc < best_val_score:
            best_val_score = val_sc
            best_model = model
            best_seed = seed

    assert best_model is not None

    # 2. Evaluate all 6 policies on 60 independent shock test scenarios
    policy_factories = [
        lambda: FixedPlanPolicyV2(),
        lambda: GreedyPolicyV2(),
        lambda: RollingMilpPolicyV2(mode="fixed_indicators_only", lookahead=8, forecast_noise=0.22, seed=42),
        lambda: ShockAwareRollingMilpPolicyV2(lookahead=8, forecast_noise=0.22, seed=42),
        lambda: PpoGuidedRollingMilpPolicyV2(best_model, lookahead=8, forecast_noise=0.22, seed=42, use_exact_milp=True),
        lambda: OracleMilpPolicyV2(),
    ]

    all_rows = []
    by_policy: dict[str, list[SimulationResultV2]] = {}
    for s in test_scenarios:
        sim = EvacuationSimulatorV2(s)
        for factory in policy_factories:
            res = sim.run(factory())
            by_policy.setdefault(res.policy, []).append(res)
            row = res.summary()
            row["profile"] = s.metadata["profile"]
            all_rows.append(row)

    summary_by_policy = {p: summarize(rs) for p, rs in by_policy.items()}

    # 3. Pareto frontier sweep (20-scenario subset for clean Wait-Cost-Overflow trade-off)
    pareto_subset = test_scenarios[:20]
    pareto_points = []
    for cw in (0.1, 0.5, 1.0, 2.5, 5.0):
        res_list = [
            EvacuationSimulatorV2(s).run(
                ShockAwareRollingMilpPolicyV2(
                    lookahead=8,
                    forecast_noise=0.22,
                    seed=42,
                    guidance=MilpGuidance(cost_weight_scale=cw),
                )
            )
            for s in pareto_subset
        ]
        m = summarize(res_list)
        m["cost_weight_scale"] = cw
        pareto_points.append(m)

    hybrid_subset_res = [
        EvacuationSimulatorV2(s).run(
            PpoGuidedRollingMilpPolicyV2(best_model, lookahead=8, forecast_noise=0.22, seed=42, use_exact_milp=True)
        )
        for s in pareto_subset
    ]
    hybrid_subset_point = summarize(hybrid_subset_res)

    # Save outputs
    csv_path = out_dir / "v2_stage2_shock_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        writer.writeheader()
        writer.writerows(all_rows)

    payload = {
        "best_seed": best_seed,
        "seed_training_records": seed_records,
        "test_scenarios": len(test_scenarios),
        "elapsed_seconds": round(time.perf_counter() - t0, 1),
        "overall": summary_by_policy,
        "pareto_frontier_20": pareto_points,
        "hybrid_on_pareto_subset_20": hybrid_subset_point,
    }
    (out_dir / "v2_stage2_summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    plot_stage2_comparison(summary_by_policy, out_dir / "v2_stage2_hybrid_comparison.png")
    plot_pareto_frontier(pareto_points, hybrid_subset_point, out_dir / "v2_stage2_pareto_frontier.png")

    print(f"\nStage 2 completed in {payload['elapsed_seconds']}s (best seed={best_seed})")
    print(f"{'方法':<24} {'平均等待(分)':>10} {'期末滞留(人)':>10} {'总超容(人时)':>10} {'拥堵时段':>8} {'成本(元)':>10}")
    print("-" * 78)
    for p, m in summary_by_policy.items():
        print(
            f"{p:<24} {m['mean_wait_minutes']:>10.2f} {m['remaining_people']:>10.1f} "
            f"{m['total_post_overflow_person_hours']:>10.1f} {m['congested_periods']:>8.2f} {m['resource_cost']:>10.1f}"
        )


if __name__ == "__main__":
    main()
