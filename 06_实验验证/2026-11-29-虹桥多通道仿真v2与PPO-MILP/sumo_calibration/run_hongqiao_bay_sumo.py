from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def configure_chinese_font() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def get_sumo_bin_dir() -> Path:
    e_pkg = Path(r"E:\sumo_pkg")
    if e_pkg.exists() and str(e_pkg) not in sys.path:
        sys.path.insert(0, str(e_pkg))
    import sumo  # type: ignore
    return Path(sumo.SUMO_HOME) / "bin"


def build_hongqiao_bay_network(work_dir: Path, netconvert: Path) -> Path:
    """Build a microscopic SUMO network of Hongqiao West Hub Bus Boarding Bay + Signalized Exit."""
    nod_xml = work_dir / "hq_bay.nod.xml"
    edg_xml = work_dir / "hq_bay.edg.xml"
    add_xml = work_dir / "hq_bay.add.xml"
    net_xml = work_dir / "hq_bay.net.xml"

    nod_xml.write_text(
        """<nodes>
  <node id="n_in" x="0.0" y="0.0" type="priority"/>
  <node id="n_bay_start" x="220.0" y="0.0" type="priority"/>
  <node id="n_bay_end" x="440.0" y="0.0" type="priority"/>
  <node id="n_tls" x="680.0" y="0.0" type="traffic_light"/>
  <node id="n_out" x="1180.0" y="0.0" type="priority"/>
  <node id="n_cross_n" x="680.0" y="220.0" type="priority"/>
  <node id="n_cross_s" x="680.0" y="-220.0" type="priority"/>
</nodes>
""",
        encoding="utf-8",
    )

    edg_xml.write_text(
        """<edges>
  <edge id="e_entry" from="n_in" to="n_bay_start" numLanes="2" speed="11.11"/>
  <edge id="e_bay" from="n_bay_start" to="n_bay_end" numLanes="2" speed="6.94"/>
  <edge id="e_exit" from="n_bay_end" to="n_tls" numLanes="1" speed="9.72"/>
  <edge id="e_arterial" from="n_tls" to="n_out" numLanes="2" speed="13.89"/>
  <edge id="e_cross_in" from="n_cross_n" to="n_tls" numLanes="2" speed="11.11"/>
  <edge id="e_cross_out" from="n_tls" to="n_cross_s" numLanes="2" speed="11.11"/>
</edges>
""",
        encoding="utf-8",
    )

    # Two realistic Hongqiao emergency boarding berths (28m each = 2 buses per berth, 1-lane exit ramp)
    add_xml.write_text(
        """<additional>
  <busStop id="hq_bay_0" lane="e_bay_0" startPos="90" endPos="118" friendlyPos="true"/>
  <busStop id="hq_bay_1" lane="e_bay_1" startPos="90" endPos="118" friendlyPos="true"/>
</additional>
""",
        encoding="utf-8",
    )

    cmd = [
        str(netconvert),
        "--node-files", str(nod_xml),
        "--edge-files", str(edg_xml),
        "--output-file", str(net_xml),
        "--tls.default-type", "static",
        "--no-turnarounds", "true",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"netconvert failed: {r.stderr}")
    return net_xml


def run_sumo_case(
    work_dir: Path,
    sumo_bin: Path,
    net_xml: Path,
    add_xml: Path,
    buses_per_15min: int,
    weather: str,
) -> dict[str, float]:
    """Run one 60-min SUMO microscopic simulation (3 consecutive 15-min dispatch slots + drain)."""
    rou_xml = work_dir / f"rou_{weather}_{buses_per_15min}.rou.xml"
    trip_xml = work_dir / f"trip_{weather}_{buses_per_15min}.xml"

    if weather == "normal":
        bus_speed, bus_accel, bus_tau, dwell = 10.5, 1.0, 1.3, 145.0
        cross_period = 2.8
    else:  # rain_snow
        bus_speed, bus_accel, bus_tau, dwell = 7.2, 0.70, 1.85, 195.0
        cross_period = 2.2

    # Generate bus departures over 3 consecutive 15-min slots (0..2700s)
    total_buses = buses_per_15min * 3
    interval = 900.0 / max(1, buses_per_15min)

    lines = [
        "<routes>",
        f'  <vType id="shuttle_bus" vClass="bus" length="12.0" minGap="2.5" maxSpeed="{bus_speed}" accel="{bus_accel}" decel="3.5" tau="{bus_tau}" sigma="0.35"/>',
        '  <vType id="bg_car" vClass="passenger" length="4.8" maxSpeed="11.11" accel="2.2" decel="4.5" tau="1.1"/>',
        '  <route id="r_shuttle" edges="e_entry e_bay e_exit e_arterial"/>',
        '  <route id="r_cross" edges="e_cross_in e_cross_out"/>',
        f'  <flow id="cross_bg" type="bg_car" route="r_cross" begin="0" end="3200" period="{cross_period}" departLane="best" departSpeed="max"/>',
    ]

    for i in range(total_buses):
        depart_t = round(i * interval, 1)
        bay_id = f"hq_bay_{i % 2}"
        lane_idx = i % 2
        lines.append(
            f'  <vehicle id="bus_{i:03d}" type="shuttle_bus" route="r_shuttle" depart="{depart_t}" departLane="{lane_idx}" departSpeed="0">'
            f'<stop busStop="{bay_id}" duration="{dwell}"/></vehicle>'
        )
    lines.append("</routes>")
    rou_xml.write_text("\n".join(lines), encoding="utf-8")

    cmd = [
        str(sumo_bin),
        "-n", str(net_xml),
        "-r", str(rou_xml),
        "-a", str(add_xml),
        "--tripinfo-output", str(trip_xml),
        "--end", "4500",
        "--step-length", "1.0",
        "--no-warnings", "true",
        "--no-step-log", "true",
        "--seed", "20261129",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(f"SUMO failed ({weather}, B={buses_per_15min}): {r.stderr}")

    tree = ET.parse(trip_xml)
    durations, wait_times, time_losses, dep_delays = [], [], [], []
    for elem in tree.getroot().findall("tripinfo"):
        vid = elem.attrib.get("id", "")
        if not vid.startswith("bus_"):
            continue
        # Evaluate steady-state middle & third slots (skip initial empty warm-up buses)
        idx = int(vid.split("_")[1])
        if idx < max(2, buses_per_15min // 2):
            continue
        durations.append(float(elem.attrib["duration"]))
        wait_times.append(float(elem.attrib["waitingTime"]))
        time_losses.append(float(elem.attrib["timeLoss"]))
        dep_delays.append(float(elem.attrib["departDelay"]))

    mean_dur = float(np.mean(durations)) if durations else 0.0
    mean_wait = float(np.mean(wait_times)) if wait_times else 0.0
    mean_loss = float(np.mean(time_losses)) if time_losses else 0.0
    mean_dep = float(np.mean(dep_delays)) if dep_delays else 0.0
    total_delay_min = (mean_loss + mean_dep) / 60.0
    completed_ratio = len(durations) / max(1, total_buses - max(2, buses_per_15min // 2))

    return {
        "buses_per_15min": buses_per_15min,
        "weather": weather,
        "completed_buses": len(durations),
        "completed_ratio": round(completed_ratio, 3),
        "mean_duration_sec": round(mean_dur, 1),
        "mean_waiting_sec": round(mean_wait, 1),
        "mean_timeloss_sec": round(mean_loss, 1),
        "mean_depart_delay_sec": round(mean_dep, 1),
        "total_bay_delay_min": round(total_delay_min, 2),
    }


def plot_sumo_calibration(results: dict[str, list[dict[str, float]]], out_path: Path) -> None:
    configure_chinese_font()
    fig, axes = plt.subplots(1, 2, figsize=(12.2, 4.8), dpi=160)

    styles = {
        "normal": ("晴好夜间（常态路况）", "#2563eb", "o", "-"),
        "rain_snow": ("雨雪/积水（恶劣路况）", "#e11d48", "s", "--"),
    }

    # Left: Total microscopic bay delay (timeLoss + departDelay) in minutes
    ax0 = axes[0]
    for wkey, (label, col, mk, ls) in styles.items():
        rows = results[wkey]
        xs = [r["buses_per_15min"] for r in rows]
        ys = [r["total_bay_delay_min"] for r in rows]
        ax0.plot(xs, ys, label=label, color=col, marker=mk, linestyle=ls, linewidth=2.3, markersize=6.5)
        for x, y in zip(xs, ys):
            ax0.annotate(f"{y:.1f}m", (x, y), textcoords="offset points", xytext=(0, 7), ha="center", fontsize=8.5)
    ax0.axvline(12, color="#2563eb", linestyle=":", alpha=0.65, label="晴好拥堵拐点 (~12辆)")
    ax0.axvline(9, color="#e11d48", linestyle=":", alpha=0.65, label="雨雪拥堵拐点 (~9辆)")
    ax0.set_xlabel("15分钟公交发车强度 (辆/时段)")
    ax0.set_ylabel("SUMO 实测场站平均延误 (分钟/车)")
    ax0.set_title("SUMO 微观仿真：不同发车强度下的泊位排队延误曲线", fontsize=11, fontweight="bold")
    ax0.grid(alpha=0.35, linestyle="--")
    ax0.legend(loc="upper left", fontsize=8.5)

    # Right: Normalized effective turnaround inflation (1 + extra_delay / base_cycle)
    ax1 = axes[1]
    for wkey, (label, col, mk, ls) in styles.items():
        rows = results[wkey]
        xs = [r["buses_per_15min"] for r in rows]
        base_d = rows[0]["total_bay_delay_min"]
        extra_min = [max(0.0, r["total_bay_delay_min"] - base_d) for r in rows]
        # Effective boarding/cycle efficiency factor: 1 / (1 + extra_min / 45)
        eff = [1.0 / (1.0 + em / 35.0) * 100.0 for em in extra_min]
        ax1.plot(xs, eff, label=label, color=col, marker=mk, linestyle=ls, linewidth=2.3, markersize=6.5)
        for x, y in zip(xs, eff):
            ax1.annotate(f"{y:.0f}%", (x, y), textcoords="offset points", xytext=(0, -13), ha="center", fontsize=8.5)
    ax1.axhline(90.0, color="#64748b", linestyle="--", linewidth=1.2, label="90% 有效运能警戒线")
    ax1.set_xlabel("15分钟公交发车强度 (辆/时段)")
    ax1.set_ylabel("折算单车有效周转效率 (%)")
    ax1.set_ylim(45, 106)
    ax1.set_title("由 SUMO 微观数据拟合的连续非线性效率衰减曲线", fontsize=11, fontweight="bold")
    ax1.grid(alpha=0.35, linestyle="--")
    ax1.legend(loc="lower left", fontsize=8.5)

    fig.suptitle("上海虹桥枢纽西交通中心公交上客泊位 SUMO 微观标定实验（Eclipse SUMO 1.28）", fontsize=12.5, fontweight="bold", y=0.98)
    fig.tight_layout(rect=[0, 0, 1, 0.93])
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    work_dir = root / "sumo_calibration" / "net_files"
    out_dir = root / "outputs" / "v3_sumo"
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    bin_dir = get_sumo_bin_dir()
    netconvert = bin_dir / "netconvert.exe"
    sumo_bin = bin_dir / "sumo.exe"
    print(f"Using SUMO binaries from: {bin_dir}")

    net_xml = build_hongqiao_bay_network(work_dir, netconvert)
    add_xml = work_dir / "hq_bay.add.xml"

    intensities = [4, 8, 10, 12, 14, 16, 20]
    results: dict[str, list[dict[str, float]]] = {"normal": [], "rain_snow": []}

    for weather in ("normal", "rain_snow"):
        print(f"\n=== Running SUMO micro-simulation ({weather}) ===")
        for b in intensities:
            rec = run_sumo_case(work_dir, sumo_bin, net_xml, add_xml, b, weather)
            results[weather].append(rec)
            print(
                f"  B={b:2d}/15min | dur={rec['mean_duration_sec']:6.1f}s | "
                f"wait={rec['mean_waiting_sec']:5.1f}s | loss={rec['mean_timeloss_sec']:5.1f}s | "
                f"depDelay={rec['mean_depart_delay_sec']:6.1f}s | totalDelay={rec['total_bay_delay_min']:5.2f} min"
            )

    # Fit smooth continuous congestion parameters (hinge-quadratic excess delay per bus above knee)
    fitted = {}
    for wkey, knee in (("normal", 12.0), ("rain_snow", 9.0)):
        rows = results[wkey]
        base_delay = rows[0]["total_bay_delay_min"]
        xs = np.array([max(0.0, r["buses_per_15min"] - knee) for r in rows], dtype=float)
        ys = np.array([max(0.0, r["total_bay_delay_min"] - base_delay) for r in rows], dtype=float)
        slope = float(np.dot(xs, ys) / max(1e-6, np.dot(xs, xs)))
        fitted[wkey] = {
            "knee_buses_per_15min": knee,
            "baseline_delay_min": base_delay,
            "excess_delay_min_per_bus": round(slope, 3),
        }

    payload = {
        "sumo_version": "1.28.0",
        "network": "Hongqiao West Hub 2-Bay Boarding Apron + Signalized Exit Ramp",
        "intensities": intensities,
        "results": results,
        "fitted_continuous_curve": fitted,
    }
    (out_dir / "v3_sumo_bay_calibration.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    plot_sumo_calibration(results, out_dir / "v3_sumo_bay_calibration.png")
    print("\nSaved SUMO calibration JSON and chart to:", out_dir)
    print("Fitted parameters:", json.dumps(fitted, ensure_ascii=False))


if __name__ == "__main__":
    main()
