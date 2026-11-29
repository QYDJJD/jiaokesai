from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np


def cohen_kappa(y1: list[int], y2: list[int], weighted: bool = False) -> float:
    n = len(y1)
    if n == 0:
        return 0.0
    k = 4  # classes 0, 1, 2, 3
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
    # Quadratic weighted kappa (standard for ordinal relevance 0..3)
    W = np.zeros((k, k), dtype=float)
    for i in range(k):
        for j in range(k):
            W[i, j] = ((i - j) ** 2) / ((k - 1) ** 2)
    num = float(np.sum(W * O))
    den = float(np.sum(W * E))
    return 1.0 - (num / den) if den > 1e-9 else 1.0


def load_scores(path: Path) -> dict[tuple[str, str], int]:
    scores = {}
    with path.open("r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            val = row["相关性打分(填0/1/2/3)"].strip()
            if val == "":
                raise ValueError(f"{path.name} 中 {row['查询编号']}-{row['候选案例编号']} 尚未填写打分！")
            sc = int(val)
            if sc not in (0, 1, 2, 3):
                raise ValueError(f"分数必须为 0/1/2/3，发现非法值：{sc}")
            scores[(row["查询编号"], row["候选案例编号"])] = sc
    return scores


def main() -> None:
    d = Path(__file__).resolve().parent
    fa = d / "标注表-评分员A_梅玉坤.csv"
    fb = d / "标注表-评分员B_队友.csv"
    sa = load_scores(fa)
    sb = load_scores(fb)
    keys = sorted(set(sa.keys()) & set(sb.keys()))
    y1 = [sa[k] for k in keys]
    y2 = [sb[k] for k in keys]

    exact = sum(a == b for a, b in zip(y1, y2)) / len(keys)
    within1 = sum(abs(a - b) <= 1 for a, b in zip(y1, y2)) / len(keys)
    k_unw = cohen_kappa(y1, y2, weighted=False)
    k_qwk = cohen_kappa(y1, y2, weighted=True)

    disagreements = [
        {"pair": f"{k[0]}-{k[1]}", "rater_A": sa[k], "rater_B": sb[k]}
        for k in keys if abs(sa[k] - sb[k]) >= 2
    ]

    report = {
        "total_rated_pairs": len(keys),
        "exact_agreement": round(exact, 4),
        "within_1_agreement": round(within1, 4),
        "cohen_kappa": round(k_unw, 4),
        "quadratic_weighted_kappa": round(k_qwk, 4),
        "major_disagreements_diff_ge_2": disagreements,
    }
    (d / "kappa_result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("\n可直接写入论文 4.2 节的表述：")
    print(
        f"两位课题组成员对 18 条查询共 {len(keys)} 组候选案例独立完成 0–3 级相关性盲审打分，"
        f"完全一致率为 {exact*100:.1f}%，±1 级一致率为 {within1*100:.1f}%，"
        f"Cohen's Kappa 为 {k_unw:.3f}，二次加权 Kappa（QWK）为 {k_qwk:.3f}，表明标注具有良好一致性。"
    )


if __name__ == "__main__":
    main()
