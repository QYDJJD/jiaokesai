from __future__ import annotations

import json
from pathlib import Path
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.stats import wilcoxon
from stable_baselines3 import PPO

from hongqiao_sim.v2_hybrid_rl import PpoGuidedRollingMilpPolicyV2
from hongqiao_sim.v2_milp import MilpGuidance, RollingMilpPolicyV2
from hongqiao_sim.v2_policies import GreedyPolicyV2
from hongqiao_sim.v2_simulator import EvacuationSimulatorV2
from run_v2_stage2_hybrid_ppo import ShockAwareRollingMilpPolicyV2, sample_shock_set


def configure_chinese_font() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def run_timed(scenario, policy):
    """Run policy on scenario while measuring per-step decision latency (ms)."""
    step_ms: list[float] = []
    orig_act = policy.act

    def timed_act(state):
        t0 = time.perf_counter()
        a = orig_act(state)
        step_ms.append((time.perf_counter() - t0) * 1000.0)
        return a

    policy.act = timed_act
    res = EvacuationSimulatorV2(scenario).run(policy)
    return res, step_ms


def paired_wilcoxon_p(a: list[float], b: list[float]) -> float:
    diff = np.asarray(a, dtype=float) - np.asarray(b, dtype=float)
    if np.all(np.abs(diff) < 1e-9):
        return 1.0
    try:
        stat = wilcoxon(diff, zero_method="wilcox", alternative="two-sided")
        return float(stat.pvalue)
    except Exception:
        return 1.0


def stats_block(values: list[float]) -> dict[str, float]:
    arr = np.asarray(values, dtype=float)
    return {
        "mean": round(float(np.mean(arr)), 3),
        "std": round(float(np.std(arr, ddof=1)), 3),
        "median": round(float(np.median(arr)), 3),
    }


def plot_noise_robustness(noise_results: dict[str, dict[str, dict[str, float]]], out_path: Path) -> None:
    configure_chinese_font()
    noises = sorted(noise_results.keys(), key=lambda x: float(x))
    x = [float(n) * 100.0 for n in noises]
    methods = [
        ("pure_mpc", "情景补全+纯滚动MILP", "#60a5fa", "o", "--"),
        ("static_bay_mpc", "情景补全+滚动MILP(静态泊位上限)", "#f59e0b", "s", "-."),
        ("ppo_milp", "情景补全+PPO引导滚动MILP", "#e11d48", "*", "-"),
    ]

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.3), dpi=160)
    panels = [
        ("mean_wait", "平均等待时间 (分钟)"),
        ("overflow_ph", "处置后安全超容 (人·小时)"),
        ("remaining", "4小时期末滞留人数 (人)"),
    ]
    for ax, (mkey, ylabel) in zip(axes, panels):
        for key, label, col, mk, ls in methods:
            ys = [noise_results[n][key][mkey] for n in noises]
            ms = 9 if mk == "*" else 6
            ax.plot(x, ys, label=label, color=col, marker=mk, markersize=ms, linestyle=ls, linewidth=2.2)
            for xi, yi in zip(x, ys):
                ax.annotate(f"{yi:.1f}", (xi, yi), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=8.5)
        ax.set_xlabel("客流预测误差水平 (%)")
        ax.set_ylabel(ylabel)
        ax.set_xticks(x)
        ax.grid(alpha=0.35, linestyle="--")

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=3, frameon=False, fontsize=9.5)
    fig.suptitle("不同预测误差水平（10% / 22% / 35%）下的抗冲击鲁棒性与静态泊位消融", fontsize=12.5, fontweight="bold", y=0.98)
    fig.tight_layout(rect=[0, 0.09, 1, 0.92])
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    t_start = time.perf_counter()
    root = Path(__file__).resolve().parent
    out_dir = root / "outputs" / "v2_paper_ablation"
    out_dir.mkdir(parents=True, exist_ok=True)

    model = PPO.load(str(root / "models" / "v2_hybrid_ppo" / "ppo_v2_guidance_seed_202"), device="cpu")
    test_scenarios = sample_shock_set(n_per_profile=12, seed=20261299, prefix="TEST")  # 60 scenarios

    factories = {
        "greedy": lambda: GreedyPolicyV2(),
        "blind_mpc": lambda: RollingMilpPolicyV2(mode="fixed_indicators_only", lookahead=8, forecast_noise=0.22, seed=42),
        "pure_mpc": lambda: ShockAwareRollingMilpPolicyV2(
            lookahead=8, forecast_noise=0.22, seed=42, guidance=MilpGuidance(allow_bay_congestion=True),
            name="情景补全+纯滚动MILP",
        ),
        "static_bay_mpc": lambda: ShockAwareRollingMilpPolicyV2(
            lookahead=8, forecast_noise=0.22, seed=42, guidance=MilpGuidance(allow_bay_congestion=False),
            name="情景补全+滚动MILP(静态泊位上限)",
        ),
        "ppo_milp": lambda: PpoGuidedRollingMilpPolicyV2(
            model, lookahead=8, forecast_noise=0.22, seed=42, use_exact_milp=True,
            name="情景补全+PPO引导滚动MILP",
        ),
    }

    per_method_metrics: dict[str, dict[str, list[float]]] = {
        k: {"wait": [], "remaining": [], "overflow_ph": [], "cost": [], "congested": [], "step_ms": []}
        for k in factories
    }

    for s in test_scenarios:
        for key, factory in factories.items():
            res, ms = run_timed(s, factory())
            per_method_metrics[key]["wait"].append(res.mean_wait_minutes)
            per_method_metrics[key]["remaining"].append(res.remaining_people)
            per_method_metrics[key]["overflow_ph"].append(res.total_post_overflow_person_minutes / 60.0)
            per_method_metrics[key]["cost"].append(res.resource_cost)
            per_method_metrics[key]["congested"].append(float(res.congested_periods))
            per_method_metrics[key]["step_ms"].extend(ms)

    summary = {}
    for key, m in per_method_metrics.items():
        lat = np.asarray(m["step_ms"], dtype=float)
        summary[key] = {
            "wait": stats_block(m["wait"]),
            "remaining": stats_block(m["remaining"]),
            "overflow_ph": stats_block(m["overflow_ph"]),
            "cost": stats_block(m["cost"]),
            "congested_mean": round(float(np.mean(m["congested"])), 2),
            "step_latency_ms": {
                "mean": round(float(np.mean(lat)), 2),
                "p95": round(float(np.percentile(lat, 95)), 2),
                "max": round(float(np.max(lat)), 2),
            },
        }

    # Paired Wilcoxon tests: ppo_milp vs every other method
    wilcoxon_vs_ppo = {}
    for key in ("greedy", "blind_mpc", "pure_mpc", "static_bay_mpc"):
        wilcoxon_vs_ppo[key] = {
            "wait_p": paired_wilcoxon_p(per_method_metrics["ppo_milp"]["wait"], per_method_metrics[key]["wait"]),
            "remaining_p": paired_wilcoxon_p(per_method_metrics["ppo_milp"]["remaining"], per_method_metrics[key]["remaining"]),
            "overflow_ph_p": paired_wilcoxon_p(per_method_metrics["ppo_milp"]["overflow_ph"], per_method_metrics[key]["overflow_ph"]),
            "cost_p": paired_wilcoxon_p(per_method_metrics["ppo_milp"]["cost"], per_method_metrics[key]["cost"]),
        }

    # Noise robustness sweep on 20-scenario subset
    subset = test_scenarios[:20]
    noise_results: dict[str, dict[str, dict[str, float]]] = {}
    for noise in (0.10, 0.22, 0.35):
        nkey = f"{noise:.2f}"
        noise_results[nkey] = {}
        n_factories = {
            "pure_mpc": lambda n=noise: ShockAwareRollingMilpPolicyV2(
                lookahead=8, forecast_noise=n, seed=42, guidance=MilpGuidance(allow_bay_congestion=True),
            ),
            "static_bay_mpc": lambda n=noise: ShockAwareRollingMilpPolicyV2(
                lookahead=8, forecast_noise=n, seed=42, guidance=MilpGuidance(allow_bay_congestion=False),
            ),
            "ppo_milp": lambda n=noise: PpoGuidedRollingMilpPolicyV2(
                model, lookahead=8, forecast_noise=n, seed=42, use_exact_milp=True,
            ),
        }
        for key, fac in n_factories.items():
            rs = [EvacuationSimulatorV2(s).run(fac()) for s in subset]
            noise_results[nkey][key] = {
                "mean_wait": round(float(np.mean([r.mean_wait_minutes for r in rs])), 2),
                "overflow_ph": round(float(np.mean([r.total_post_overflow_person_minutes / 60.0 for r in rs])), 2),
                "remaining": round(float(np.mean([r.remaining_people for r in rs])), 1),
                "cost": round(float(np.mean([r.resource_cost for r in rs])), 1),
            }

    plot_noise_robustness(noise_results, out_dir / "v2_paper_noise_robustness.png")

    payload = {
        "scenarios": len(test_scenarios),
        "elapsed_seconds": round(time.perf_counter() - t_start, 1),
        "summary_mean_std_latency": summary,
        "wilcoxon_vs_ppo": wilcoxon_vs_ppo,
        "noise_robustness_20": noise_results,
    }
    (out_dir / "v2_paper_ablation_summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print(f"Paper ablation finished in {payload['elapsed_seconds']}s")
    print("\n=== 60-Scenario Ablation (Mean ± SD & Step Latency) ===")
    for k, v in summary.items():
        print(
            f"{k:15s} | wait={v['wait']['mean']:.2f}±{v['wait']['std']:.2f}m | "
            f"rem={v['remaining']['mean']:.1f}±{v['remaining']['std']:.1f} | "
            f"ov={v['overflow_ph']['mean']:.1f}±{v['overflow_ph']['std']:.1f}ph | "
            f"cost={v['cost']['mean']:.0f} | cong={v['congested_mean']:.2f} | "
            f"lat={v['step_latency_ms']['mean']:.1f}ms (P95={v['step_latency_ms']['p95']:.1f}ms)"
        )
    print("\n=== Paired Wilcoxon p-values (ppo_milp vs baseline) ===")
    for k, v in wilcoxon_vs_ppo.items():
        print(f"  vs {k:15s}: wait_p={v['wait_p']:.3e}, rem_p={v['remaining_p']:.3e}, ov_p={v['overflow_ph_p']:.3e}, cost_p={v['cost_p']:.3e}")
    print("\n=== Noise Robustness (20 scenarios) ===")
    print(json.dumps(noise_results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
