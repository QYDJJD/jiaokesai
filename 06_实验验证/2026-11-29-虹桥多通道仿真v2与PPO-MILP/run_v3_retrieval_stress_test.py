from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from hongqiao_sim.hybrid_retrieval import HybridScenarioRetriever
from run_v2_stage3_retrieval import indicator_recall, mrr_at_k, ndcg_at_k, recall_at_k


def configure_chinese_font() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def mask_structure(struct: dict, keep_keys: tuple[str, ...]) -> dict:
    return {k: (v if k in keep_keys else None) for k, v in struct.items()}


def main() -> None:
    root = Path(__file__).resolve().parent
    out_dir = root / "outputs" / "v3_retrieval_stress"
    out_dir.mkdir(parents=True, exist_ok=True)

    materials = json.loads((root / "data" / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
    queries = json.loads((root / "data" / "retrieval_benchmark_v2.json").read_text(encoding="utf-8"))["queries"]
    by_id = {m["id"]: m for m in materials}
    retriever = HybridScenarioRetriever(materials, enable_dense=True)

    # 3 information completeness levels simulating progressive emergency reporting
    regimes = {
        "full_6_fields": ("event_type", "causes", "modes", "period", "scale", "cross_mode"),
        "partial_3_fields": ("event_type", "causes", "period"),
        "early_1_field": ("event_type",),
    }

    results = {}
    for rname, keep in regimes.items():
        bm25_n5, dense_n5, tri_n5, tri_rec, tri_ind = [], [], [], [], []
        for q in queries:
            masked_s = mask_structure(q["structure"], keep)
            res = retriever.retrieve(masked_s, q["text"], top_k=len(materials))
            rk_bm25 = [r.material["id"] for r in sorted(res, key=lambda r: r.bm25_score, reverse=True)]
            rk_dense = [r.material["id"] for r in sorted(res, key=lambda r: (r.dense_score or -1.0), reverse=True)]
            rk_tri = [r.material["id"] for r in res]

            bm25_n5.append(ndcg_at_k(rk_bm25, q["relevance"], 5))
            dense_n5.append(ndcg_at_k(rk_dense, q["relevance"], 5))
            tri_n5.append(ndcg_at_k(rk_tri, q["relevance"], 5))
            tri_rec.append(recall_at_k(rk_tri, q["relevance"], 5))
            tri_ind.append(indicator_recall(rk_tri, by_id, q["expected_indicators"], 3))

        results[rname] = {
            "bm25_ndcg5": round(float(np.mean(bm25_n5)), 4),
            "dense_ndcg5": round(float(np.mean(dense_n5)), 4),
            "three_way_ndcg5": round(float(np.mean(tri_n5)), 4),
            "three_way_recall5": round(float(np.mean(tri_rec)), 4),
            "three_way_ind_recall3": round(float(np.mean(tri_ind)), 4),
        }

    (out_dir / "v3_retrieval_stress_results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    configure_chinese_font()
    labels = ["刚接警(仅知1字段)", "中期核查(已知3字段)", "完整字段(6字段)"]
    keys = ["early_1_field", "partial_3_fields", "full_6_fields"]
    x = np.arange(len(keys))
    w = 0.24
    fig, ax = plt.subplots(figsize=(8.6, 4.6), dpi=160)
    for i, (mkey, mlab, col) in enumerate([
        ("bm25_ndcg5", "BM25 (词法)", "#94a3b8"),
        ("dense_ndcg5", "BGE-small-zh (中文语义)", "#60a5fa"),
        ("three_way_ndcg5", "BM25+BGE+CBR (三路融合)", "#10b981"),
    ]):
        vals = [results[k][mkey] for k in keys]
        bars = ax.bar(x + (i - 1) * w, vals, w, label=mlab, color=col, edgecolor="#1e293b", linewidth=0.5)
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.012, f"{v:.3f}", ha="center", va="bottom", fontsize=8.5, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=10, fontweight="bold")
    ax.set_ylim(0.65, 0.96)
    ax.set_ylabel("NDCG@5 (↑越高越好)")
    ax.set_title("结构化字段逐步缺失压力测试：三路混合检索的冷启动鲁棒性", fontsize=12, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="upper left", frameon=True, fontsize=9)
    fig.tight_layout()
    fig.savefig(out_dir / "v3_retrieval_stress_test.png", bbox_inches="tight")
    plt.close(fig)

    print("Retrieval stress test results:")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
