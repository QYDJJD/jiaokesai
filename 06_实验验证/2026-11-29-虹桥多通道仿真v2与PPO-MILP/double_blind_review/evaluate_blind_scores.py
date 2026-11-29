from __future__ import annotations

import csv
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hongqiao_sim.hybrid_retrieval import HybridScenarioRetriever


def dcg(rels: list[float]) -> float:
    return sum((2**r - 1) / math.log2(i + 2) for i, r in enumerate(rels))


def ndcg_at_k(ranked_ids: list[str], rel_map: dict[str, float], k: int = 5) -> float:
    actual = dcg([rel_map.get(mid, 0.0) for mid in ranked_ids[:k]])
    ideal = dcg(sorted(rel_map.values(), reverse=True)[:k])
    return actual / ideal if ideal > 0 else 0.0


def recall_at_k(ranked_ids: list[str], rel_map: dict[str, float], k: int = 5, min_rel: float = 2.0) -> float:
    targets = {mid for mid, r in rel_map.items() if r >= min_rel}
    if not targets:
        return 1.0
    hits = len(targets.intersection(ranked_ids[:k]))
    return hits / len(targets)


def mrr_at_k(ranked_ids: list[str], rel_map: dict[str, float], k: int = 5, min_rel: float = 3.0) -> float:
    for i, mid in enumerate(ranked_ids[:k]):
        if rel_map.get(mid, 0.0) >= min_rel:
            return 1.0 / (i + 1)
    return 0.0


def cohen_kappa(y1: list[int], y2: list[int], weighted: bool = False) -> float:
    n = len(y1)
    if n == 0:
        return 0.0
    k = 4
    O = np.zeros((k, k), dtype=float)
    for a, b in zip(y1, y2):
        O[a, b] += 1.0
    O /= n
    p1 = O.sum(axis=1)
    p2 = O.sum(axis=0)
    E = np.outer(p1, p2)
    if not weighted:
        po = float(np.trace(O))
        pe = float(np.trace(E))
        return (po - pe) / (1.0 - pe) if abs(1.0 - pe) > 1e-9 else 1.0
    W = np.zeros((k, k), dtype=float)
    for i in range(k):
        for j in range(k):
            W[i, j] = ((i - j) ** 2) / ((k - 1) ** 2)
    num = float(np.sum(W * O))
    den = float(np.sum(W * E))
    return 1.0 - (num / den) if den > 1e-9 else 1.0


def load_scores(path: Path) -> dict[tuple[str, str], int] | None:
    if not path.exists():
        return None
    scores: dict[tuple[str, str], int] = {}
    with path.open("r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            val = row["相关性打分(填0/1/2/3)"].strip()
            if val == "":
                return None
            sc = int(val)
            if sc not in (0, 1, 2, 3):
                raise ValueError(f"Invalid score {sc} in {path.name}")
            scores[(row["查询编号"].strip(), row["候选案例编号"].strip())] = sc
    return scores


def main() -> None:
    d = Path(__file__).resolve().parent
    sa = load_scores(d / "标注表-评分员A_梅玉坤.csv")
    sb = load_scores(d / "标注表-评分员B_队友.csv")
    if sa is None:
        raise RuntimeError("标注表-评分员A_梅玉坤.csv 尚未填写完整")

    dual_mode = sb is not None
    keys = sorted(sa.keys())

    # Build per-query blind relevance map
    blind_rel_by_q: dict[str, dict[str, float]] = {}
    for qid, cid in keys:
        score = (sa[(qid, cid)] + sb[(qid, cid)]) / 2.0 if dual_mode else float(sa[(qid, cid)])
        blind_rel_by_q.setdefault(qid, {})[cid] = score

    materials = json.loads((ROOT / "data" / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
    bench = json.loads((ROOT / "data" / "retrieval_benchmark_v2.json").read_text(encoding="utf-8"))
    queries = bench["queries"]

    # Agreement with original benchmark labels on the 108 pooled pairs
    orig_map: dict[tuple[str, str], int] = {}
    for q in queries:
        for cid, rel in q["relevance"].items():
            orig_map[(q["id"], cid)] = int(rel)
    y_human = [sa[k] for k in keys]
    y_orig = [orig_map.get(k, 0) for k in keys]
    spear_r, spear_p = spearmanr(y_human, y_orig)
    agreement_vs_orig = {
        "pairs": len(keys),
        "exact_agreement": round(sum(a == b for a, b in zip(y_human, y_orig)) / len(keys), 4),
        "within_1_agreement": round(sum(abs(a - b) <= 1 for a, b in zip(y_human, y_orig)) / len(keys), 4),
        "quadratic_weighted_kappa": round(cohen_kappa(y_human, y_orig, weighted=True), 4),
        "spearman_rho": round(float(spear_r), 4),
        "spearman_p": float(spear_p),
    }

    retriever = HybridScenarioRetriever(materials, enable_dense=True)
    methods = ("bm25_only", "dense_only", "rrf_fusion", "hybrid_cbr_rerank")
    metrics_acc: dict[str, dict[str, list[float]]] = {
        m: {"ndcg_at_5": [], "recall_at_5": [], "mrr_at_5": []}
        for m in methods
    }

    for q in queries:
        all_results = retriever.retrieve(q["structure"], q["text"], top_k=len(materials))

        def rrf_text(r) -> float:
            return 1.0 / (60 + r.ranks["bm25"]) + (1.0 / (60 + r.ranks["dense"]) if "dense" in r.ranks else 0.0)

        rankings = {
            "bm25_only": [r.material["id"] for r in sorted(all_results, key=lambda r: r.bm25_score, reverse=True)],
            "dense_only": [r.material["id"] for r in sorted(all_results, key=lambda r: (r.dense_score or -1.0), reverse=True)],
            "rrf_fusion": [r.material["id"] for r in sorted(all_results, key=rrf_text, reverse=True)],
            "hybrid_cbr_rerank": [r.material["id"] for r in all_results],
        }
        rel_map = blind_rel_by_q.get(q["id"], {})
        for m in methods:
            rk = rankings[m]
            metrics_acc[m]["ndcg_at_5"].append(ndcg_at_k(rk, rel_map, 5))
            metrics_acc[m]["recall_at_5"].append(recall_at_k(rk, rel_map, 5, min_rel=2.0))
            metrics_acc[m]["mrr_at_5"].append(mrr_at_k(rk, rel_map, 5, min_rel=2.5 if dual_mode else 3.0))

    summary = {
        m: {k: round(float(np.mean(vs)), 4) for k, vs in md.items()}
        for m, md in metrics_acc.items()
    }

    payload = {
        "mode": "dual_blind" if dual_mode else "single_annotator_blind",
        "rated_pairs": len(keys),
        "queries_count": len(queries),
        "rater_A_distribution": {str(v): sum(1 for x in y_human if x == v) for v in (0, 1, 2, 3)},
        "human_vs_original_benchmark": agreement_vs_orig,
        "blind_retrieval_metrics": summary,
    }
    if dual_mode and sb is not None:
        yb = [sb[k] for k in keys]
        payload["inter_annotator"] = {
            "exact_agreement": round(sum(a == b for a, b in zip(y_human, yb)) / len(keys), 4),
            "within_1_agreement": round(sum(abs(a - b) <= 1 for a, b in zip(y_human, yb)) / len(keys), 4),
            "cohen_kappa": round(cohen_kappa(y_human, yb, weighted=False), 4),
            "quadratic_weighted_kappa": round(cohen_kappa(y_human, yb, weighted=True), 4),
        }

    out_path = d / "blind_eval_result.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
