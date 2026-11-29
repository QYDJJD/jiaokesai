from __future__ import annotations

import csv
import json
from pathlib import Path
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from hongqiao_sim.v2_milp import OracleMilpPolicyV2, RollingMilpPolicyV2
from hongqiao_sim.v2_policies import FixedPlanPolicyV2, GreedyPolicyV2
from hongqiao_sim.v2_scenario import CORRIDOR_NAMES, sample_v2_scenario
from hongqiao_sim.v2_simulator import EvacuationSimulatorV2, SimulationResultV2


PROFILES = (
    "double_surge_metro_cutoff",
    "snow_road_congestion",
    "od_far_suburb_surge",
    "holding_zone_closure",
    "mixed_compound_disruption",
)

PROFILE_LABELS = {
    "double_surge_metro_cutoff": "双波客流+地铁停运",
    "snow_road_congestion": "雨雪道路拥堵",
    "od_far_suburb_surge": "远郊OD偏移激增",
    "holding_zone_closure": "局部候车区封闭",
    "mixed_compound_disruption": "复合突发事件",
}


def configure_chinese_font() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def build_benchmark_scenarios(per_profile: int = 12, seed: int = 20261129):
    rng = np.random.default_rng(seed)
    scenarios = []
    idx = 0
    for prof in PROFILES:
        for k in range(per_profile):
            idx += 1
            s = sample_v2_scenario(rng, scenario_id=f"V2_T{idx:02d}_{prof[:4].upper()}_{k+1}", profile=prof)
            scenarios.append(s)
    return scenarios


def summarize_group(results: list[SimulationResultV2]) -> dict[str, float]:
    n = len(results)
    if n == 0:
        return {}
    return {
        "n": n,
        "mean_wait_minutes": float(np.mean([r.mean_wait_minutes for r in results])),
        "remaining_people": float(np.mean([r.remaining_people for r in results])),
        "total_post_overflow_person_hours": float(
            np.mean([r.total_post_overflow_person_minutes / 60.0 for r in results])
        ),
        "corridor_post_overflow_person_hours": float(
            np.mean([r.corridor_post_overflow_person_minutes / 60.0 for r in results])
        ),
        "hub_post_overflow_person_hours": float(
            np.mean([r.hub_post_overflow_person_minutes / 60.0 for r in results])
        ),
        "resource_cost": float(np.mean([r.resource_cost for r in results])),
        "congested_periods": float(np.mean([r.congested_periods for r in results])),
        "bus_dispatches": float(np.mean([r.bus_dispatches for r in results])),
        "taxi_dispatches": float(np.mean([r.taxi_dispatches for r in results])),
    }


def plot_overall_comparison(summary_by_policy: dict[str, dict[str, float]], out_path: Path) -> None:
    configure_chinese_font()
    policies = list(summary_by_policy.keys())
    short_names = [
        p.replace("仅固定指标+滚动MILP", "仅固定指标\n+滚动MILP")
        .replace("情景补全+滚动MILP", "情景补全\n+滚动MILP")
        .replace("全知MILP(上界)", "全知MILP\n(上界)")
        for p in policies
    ]
    colors = ["#94a3b8", "#f59e0b", "#60a5fa", "#10b981", "#6366f1"]

    fig, axes = plt.subplots(2, 2, figsize=(12, 8.2), dpi=160)
    metrics = [
        ("mean_wait_minutes", "平均等待时间 (分钟)", "↓ 越低越好"),
        ("total_post_overflow_person_hours", "处置后安全超容 (人·小时)", "↓ 越低越好"),
        ("remaining_people", "4小时期末滞留人数 (人)", "↓ 越低越好"),
        ("resource_cost", "综合资源调用成本 (元)", "↓ 越低越好"),
    ]
    for ax, (key, title, subtitle) in zip(axes.flat, metrics):
        vals = [summary_by_policy[p][key] for p in policies]
        bars = ax.bar(short_names, vals, color=colors[: len(policies)], width=0.58, edgecolor="#1e293b", linewidth=0.6)
        ax.set_title(f"{title}  ({subtitle})", fontsize=11.5, fontweight="bold", pad=8)
        ax.grid(axis="y", linestyle="--", alpha=0.35)
        ax.set_axisbelow(True)
        ymax = max(vals) * 1.18 if max(vals) > 0 else 1.0
        ax.set_ylim(0, ymax)
        for bar, v in zip(bars, vals):
            fmt = f"{v:.1f}" if key != "resource_cost" else f"{v:,.0f}"
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                v + ymax * 0.02,
                fmt,
                ha="center",
                va="bottom",
                fontsize=9.5,
                fontweight="bold",
            )
    fig.suptitle("虹桥多通道仿真 v2：60组突发情景各方法对比（第一阶段）", fontsize=14, fontweight="bold", y=0.98)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def plot_case_study_dynamics(scenario, results_map: dict[str, SimulationResultV2], out_path: Path) -> None:
    configure_chinese_font()
    periods = np.arange(1, scenario.periods + 1) * scenario.step_minutes
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.5), dpi=160, sharey=False)
    style_map = {
        "固定预案": ("#94a3b8", "--", 1.8),
        "贪心规则": ("#f59e0b", "-.", 2.0),
        "仅固定指标+滚动MILP": ("#3b82f6", ":", 2.2),
        "情景补全+滚动MILP": ("#10b981", "-", 2.6),
        "全知MILP(上界)": ("#6366f1", "-", 1.8),
    }

    for c in range(scenario.num_corridors):
        ax = axes[c]
        for pname, res in results_map.items():
            color, ls, lw = style_map[pname]
            q_series = [rec.queue_after_service[c] for rec in res.records]
            ax.plot(periods, q_series, label=pname, color=color, linestyle=ls, linewidth=lw)
        ax.axhline(
            scenario.corridor_safety_capacity[c],
            color="#ef4444",
            linestyle="--",
            linewidth=1.3,
            label="分区安全容量",
        )
        ax.set_title(CORRIDOR_NAMES[c], fontsize=10.5, fontweight="bold")
        ax.set_xlabel("处置时间 (分钟)")
        if c == 0:
            ax.set_ylabel("处置后滞留人数 (人)")
        ax.grid(alpha=0.3, linestyle="--")

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=6, frameon=False, fontsize=9.5)
    fig.suptitle(
        f"典型复合情景分通道疏散动态：{scenario.scenario_id}（{PROFILE_LABELS.get(scenario.metadata.get('profile',''), '')}）",
        fontsize=12.5,
        fontweight="bold",
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0.08, 1, 0.93])
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    t_start = time.perf_counter()
    out_dir = Path(__file__).resolve().parent / "outputs" / "v2_stage1"
    out_dir.mkdir(parents=True, exist_ok=True)

    scenarios = build_benchmark_scenarios(per_profile=12, seed=20261129)
    policy_factories = [
        lambda: FixedPlanPolicyV2(),
        lambda: GreedyPolicyV2(),
        lambda: RollingMilpPolicyV2(mode="fixed_indicators_only", lookahead=8, forecast_noise=0.10, seed=42),
        lambda: RollingMilpPolicyV2(mode="scenario_completed", lookahead=8, forecast_noise=0.10, seed=42),
        lambda: OracleMilpPolicyV2(),
    ]

    all_rows: list[dict] = []
    by_policy: dict[str, list[SimulationResultV2]] = {}
    by_profile_policy: dict[str, dict[str, list[SimulationResultV2]]] = {p: {} for p in PROFILES}
    case_study_results: dict[str, SimulationResultV2] = {}
    case_scenario = scenarios[-1]  # a compound disruption scenario

    for s in scenarios:
        sim = EvacuationSimulatorV2(s)
        prof = s.metadata["profile"]
        for factory in policy_factories:
            pol = factory()
            res = sim.run(pol)
            by_policy.setdefault(res.policy, []).append(res)
            by_profile_policy[prof].setdefault(res.policy, []).append(res)
            row = res.summary()
            row["profile"] = prof
            all_rows.append(row)
            if s.scenario_id == case_scenario.scenario_id:
                case_study_results[res.policy] = res

    elapsed = time.perf_counter() - t_start

    # Save per-scenario CSV
    csv_path = out_dir / "v2_stage1_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        writer.writeheader()
        writer.writerows(all_rows)

    summary_by_policy = {p: summarize_group(rs) for p, rs in by_policy.items()}
    summary_by_profile = {
        prof: {p: summarize_group(rs) for p, rs in pmap.items()}
        for prof, pmap in by_profile_policy.items()
    }

    # Compute key relative improvements (scenario_completed vs greedy, vs blind MPC, vs fixed)
    inf = summary_by_policy["情景补全+滚动MILP"]
    blind = summary_by_policy["仅固定指标+滚动MILP"]
    greedy = summary_by_policy["贪心规则"]
    fixed = summary_by_policy["固定预案"]
    oracle = summary_by_policy["全知MILP(上界)"]

    def pct_reduction(base: float, improved: float) -> float:
        return (base - improved) / base * 100.0 if base > 1e-9 else 0.0

    gains = {
        "informed_vs_fixed": {
            "wait_reduction_pct": pct_reduction(fixed["mean_wait_minutes"], inf["mean_wait_minutes"]),
            "overflow_reduction_pct": pct_reduction(fixed["total_post_overflow_person_hours"], inf["total_post_overflow_person_hours"]),
            "backlog_reduction_pct": pct_reduction(fixed["remaining_people"], inf["remaining_people"]),
            "cost_reduction_pct": pct_reduction(fixed["resource_cost"], inf["resource_cost"]),
        },
        "informed_vs_greedy": {
            "wait_reduction_pct": pct_reduction(greedy["mean_wait_minutes"], inf["mean_wait_minutes"]),
            "overflow_reduction_pct": pct_reduction(greedy["total_post_overflow_person_hours"], inf["total_post_overflow_person_hours"]),
            "backlog_reduction_pct": pct_reduction(greedy["remaining_people"], inf["remaining_people"]),
            "cost_reduction_pct": pct_reduction(greedy["resource_cost"], inf["resource_cost"]),
        },
        "informed_vs_blind_mpc": {
            "wait_reduction_pct": pct_reduction(blind["mean_wait_minutes"], inf["mean_wait_minutes"]),
            "overflow_reduction_pct": pct_reduction(blind["total_post_overflow_person_hours"], inf["total_post_overflow_person_hours"]),
            "backlog_reduction_pct": pct_reduction(blind["remaining_people"], inf["remaining_people"]),
            "cost_reduction_pct": pct_reduction(blind["resource_cost"], inf["resource_cost"]),
        },
        "oracle_gap_vs_informed": {
            "wait_gap_pct": pct_reduction(inf["mean_wait_minutes"], oracle["mean_wait_minutes"]),
            "overflow_gap_pct": pct_reduction(inf["total_post_overflow_person_hours"], oracle["total_post_overflow_person_hours"]),
            "backlog_gap_pct": pct_reduction(inf["remaining_people"], oracle["remaining_people"]),
        },
    }

    summary_payload = {
        "benchmark_scenarios": len(scenarios),
        "elapsed_seconds": round(elapsed, 2),
        "overall": summary_by_policy,
        "by_profile": summary_by_profile,
        "relative_gains": gains,
    }
    json_path = out_dir / "v2_stage1_summary.json"
    json_path.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    plot_overall_comparison(summary_by_policy, out_dir / "v2_stage1_overall_comparison.png")
    plot_case_study_dynamics(case_scenario, case_study_results, out_dir / "v2_stage1_case_dynamics.png")

    print(f"Finished {len(scenarios)} scenarios x 5 policies in {elapsed:.1f}s")
    print("\n=== Overall Mean Metrics (60 scenarios) ===")
    header = f"{'方法':<20} {'平均等待(分)':>12} {'期末滞留(人)':>12} {'总超容(人时)':>12} {'拥堵时段':>8} {'成本(元)':>12}"
    print(header)
    print("-" * len(header))
    for pname, m in summary_by_policy.items():
        print(
            f"{pname:<20} {m['mean_wait_minutes']:>12.2f} {m['remaining_people']:>12.1f} "
            f"{m['total_post_overflow_person_hours']:>12.1f} {m['congested_periods']:>8.2f} {m['resource_cost']:>12.1f}"
        )
    print("\n=== Relative Gains (情景补全+滚动MILP) ===")
    print(json.dumps(gains, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
