from __future__ import annotations

import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hongqiao_sim.hybrid_retrieval import HybridScenarioRetriever


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    out_dir = root / "double_blind_review"
    out_dir.mkdir(parents=True, exist_ok=True)

    materials = json.loads((root / "data" / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
    queries = json.loads((root / "data" / "retrieval_benchmark_v2.json").read_text(encoding="utf-8"))["queries"]
    by_id = {m["id"]: m for m in materials}
    retriever = HybridScenarioRetriever(materials, enable_dense=False)

    # For each of the 18 queries, create a pooled candidate set (top-6 union, blinded & shuffled by ID)
    rows = []
    for q in queries:
        res = retriever.retrieve(q["structure"], q["text"], top_k=6)
        cand_ids = sorted({r.material["id"] for r in res} | set(q["relevance"].keys()))[:6]
        for mid in cand_ids:
            m = by_id[mid]
            rows.append({
                "查询编号": q["id"],
                "当前突发事件描述": q["text"],
                "候选案例编号": mid,
                "候选案例标题": m["title"],
                "候选案例关键事实": "；".join(m.get("known_facts", [])),
                "候选推荐指标": ", ".join(m.get("candidate_indicators", [])),
                "相关性打分(填0/1/2/3)": "",
                "备注(可选)": "",
            })

    fieldnames = list(rows[0].keys())
    for fname in ("标注表-评分员A_梅玉坤.csv", "标注表-评分员B_队友.csv"):
        p = out_dir / fname
        with p.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)
        print(f"Generated blind review sheet: {p} ({len(rows)} pairs)")


if __name__ == "__main__":
    main()
