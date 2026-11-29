from __future__ import annotations

import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from hongqiao_sim.hybrid_retrieval import HybridScenarioRetriever


def configure_chinese_font() -> None:
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False


def dcg(rels: list[int]) -> float:
    return sum((2**r - 1) / math.log2(i + 2) for i, r in enumerate(rels))


def ndcg_at_k(ranked_ids: list[str], rel_map: dict[str, int], k: int = 5) -> float:
    actual = dcg([rel_map.get(mid, 0) for mid in ranked_ids[:k]])
    ideal = dcg(sorted(rel_map.values(), reverse=True)[:k])
    return actual / ideal if ideal > 0 else 0.0


def recall_at_k(ranked_ids: list[str], rel_map: dict[str, int], k: int = 5, min_rel: int = 2) -> float:
    targets = {mid for mid, r in rel_map.items() if r >= min_rel}
    if not targets:
        return 1.0
    hits = len(targets.intersection(ranked_ids[:k]))
    return hits / len(targets)


def mrr_at_k(ranked_ids: list[str], rel_map: dict[str, int], k: int = 5, min_rel: int = 3) -> float:
    for i, mid in enumerate(ranked_ids[:k]):
        if rel_map.get(mid, 0) >= min_rel:
            return 1.0 / (i + 1)
    return 0.0


def indicator_recall(
    ranked_ids: list[str],
    materials_by_id: dict[str, dict],
    expected_indicators: list[str],
    k: int = 3,
) -> float:
    if not expected_indicators:
        return 1.0
    found: set[str] = set()
    for mid in ranked_ids[:k]:
        mat = materials_by_id.get(mid)
        if mat:
            found.update(mat.get("candidate_indicators", []))
    return len(found.intersection(expected_indicators)) / len(expected_indicators)


def plot_retrieval_comparison(summary: dict[str, dict[str, float]], out_path: Path) -> None:
    configure_chinese_font()
    methods = list(summary.keys())
    labels = ["BM25\n(词法)", "BGE中文向量\n(语义)", "BM25+BGE\n(RRF融合)", "混合召回+\n结构化CBR重排"]
    metrics = [
        ("ndcg_at_5", "NDCG@5"),
        ("recall_at_5", "Recall@5 (相关度≥2)"),
        ("mrr_at_5", "MRR@5 (最相关)"),
        ("indicator_recall_at_3", "缺失指标发现率@3"),
    ]
    x = np.arange(len(metrics))
    width = 0.19
    colors = ["#94a3b8", "#60a5fa", "#f59e0b", "#10b981"]

    fig, ax = plt.subplots(figsize=(10.5, 5.2), dpi=160)
    for i, (mkey, label, col) in enumerate(zip(methods, labels, colors)):
        vals = [summary[mkey][k] for k, _ in metrics]
        bars = ax.bar(x + (i - 1.5) * width, vals, width, label=label.replace("\n", " "), color=col, edgecolor="#1e293b", linewidth=0.5)
        for bar, v in zip(bars, vals):
            ax.text(bar.get_x() + bar.get_width() / 2, v + 0.015, f"{v:.3f}", ha="center", va="bottom", fontsize=8, fontweight="bold")

    ax.set_xticks(x)
    ax.set_xticklabels([t for _, t in metrics], fontsize=10.5, fontweight="bold")
    ax.set_ylim(0, 1.12)
    ax.set_ylabel("得分 (0~1, ↑越高越好)")
    ax.set_title("扩充情景库（28条案例 / 18条评测查询）混合检索与缺失指标发现对比", fontsize=12.5, fontweight="bold", pad=28)
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.set_axisbelow(True)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, 1.09), ncol=4, frameon=False, fontsize=9)
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    root = Path(__file__).resolve().parent
    out_dir = root / "outputs" / "v2_stage3"
    out_dir.mkdir(parents=True, exist_ok=True)

    materials = json.loads((root / "data" / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
    bench = json.loads((root / "data" / "retrieval_benchmark_v2.json").read_text(encoding="utf-8"))
    queries = bench["queries"]
    by_id = {m["id"]: m for m in materials}

    retriever = HybridScenarioRetriever(materials, enable_dense=True)

    methods = ("bm25_only", "dense_only", "rrf_fusion", "hybrid_cbr_rerank")
    scores: dict[str, dict[str, list[float]]] = {
        m: {"ndcg_at_5": [], "recall_at_5": [], "mrr_at_5": [], "indicator_recall_at_3": []}
        for m in methods
    }

    per_query = []
    for q in queries:
        all_results = retriever.retrieve(q["structure"], q["text"], top_k=len(materials))
        # Compute BM25+Dense RRF cleanly from their ranks, and CBR rerank with RRF tie-breaker
        def rrf_text(r) -> float:
            return 1.0 / (60 + r.ranks["bm25"]) + (1.0 / (60 + r.ranks["dense"]) if "dense" in r.ranks else 0.0)

        rankings = {
            "bm25_only": [r.material["id"] for r in sorted(all_results, key=lambda r: r.bm25_score, reverse=True)],
            "dense_only": [r.material["id"] for r in sorted(all_results, key=lambda r: (r.dense_score or -1.0), reverse=True)],
            "rrf_fusion": [r.material["id"] for r in sorted(all_results, key=rrf_text, reverse=True)],
            "hybrid_cbr_rerank": [r.material["id"] for r in all_results],
        }
        q_row = {"query_id": q["id"], "top3_hybrid": rankings["hybrid_cbr_rerank"][:3]}
        for m in methods:
            rk = rankings[m]
            n5 = ndcg_at_k(rk, q["relevance"], 5)
            r5 = recall_at_k(rk, q["relevance"], 5)
            m5 = mrr_at_k(rk, q["relevance"], 5)
            ir3 = indicator_recall(rk, by_id, q["expected_indicators"], 3)
            scores[m]["ndcg_at_5"].append(n5)
            scores[m]["recall_at_5"].append(r5)
            scores[m]["mrr_at_5"].append(m5)
            scores[m]["indicator_recall_at_3"].append(ir3)
            q_row[m] = {"ndcg_at_5": round(n5, 4), "indicator_recall_at_3": round(ir3, 4)}
        per_query.append(q_row)

    summary = {
        m: {k: round(float(np.mean(vs)), 4) for k, vs in md.items()}
        for m, md in scores.items()
    }
    payload = {
        "materials_count": len(materials),
        "queries_count": len(queries),
        "dense_model_used": retriever.model_name,
        "summary": summary,
        "per_query": per_query,
    }
    (out_dir / "v2_stage3_retrieval_results.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    plot_retrieval_comparison(summary, out_dir / "v2_stage3_retrieval_comparison.png")

    print(f"Evaluated {len(queries)} queries over {len(materials)} scenario materials (dense={retriever.model_name})")
    print(f"{'检索方法':<22} {'NDCG@5':>9} {'Recall@5':>10} {'MRR@5':>9} {'指标发现率@3':>12}")
    print("-" * 66)
    for m, s in summary.items():
        print(
            f"{m:<22} {s['ndcg_at_5']:>9.4f} {s['recall_at_5']:>10.4f} "
            f"{s['mrr_at_5']:>9.4f} {s['indicator_recall_at_3']:>12.4f}"
        )


if __name__ == "__main__":
    main()
