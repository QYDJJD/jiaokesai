from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np


def tokenize(text: str) -> list[str]:
    text = text.lower()
    chinese = re.findall(r"[\u4e00-\u9fff]", text)
    bigrams = ["".join(chinese[i : i + 2]) for i in range(len(chinese) - 1)]
    latin = re.findall(r"[a-z0-9_]+", text)
    return chinese + bigrams + latin


def material_text(material: dict[str, Any]) -> str:
    fields = [
        material.get("title", ""),
        material.get("event_type", ""),
        " ".join(material.get("causes", [])),
        material.get("period", ""),
        " ".join(material.get("modes", [])),
        " ".join(material.get("known_facts", [])),
        " ".join(material.get("unknowns", [])),
        material.get("snippet", ""),
    ]
    return "。".join(str(value) for value in fields if value)


class BM25:
    def __init__(self, documents: list[str], k1: float = 1.5, b: float = 0.75):
        self.tokens = [tokenize(document) for document in documents]
        self.k1 = k1
        self.b = b
        self.avgdl = sum(map(len, self.tokens)) / max(1, len(self.tokens))
        df = Counter()
        for document in self.tokens:
            df.update(set(document))
        n = len(self.tokens)
        self.idf = {term: math.log(1 + (n - freq + 0.5) / (freq + 0.5)) for term, freq in df.items()}

    def scores(self, query: str) -> np.ndarray:
        query_terms = tokenize(query)
        result = []
        for document in self.tokens:
            tf = Counter(document)
            length = len(document)
            score = 0.0
            for term in query_terms:
                frequency = tf.get(term, 0)
                if not frequency:
                    continue
                denominator = frequency + self.k1 * (1 - self.b + self.b * length / max(1, self.avgdl))
                score += self.idf.get(term, 0.0) * frequency * (self.k1 + 1) / denominator
            result.append(score)
        return np.asarray(result, dtype=float)


STRUCTURED_WEIGHTS = {
    "event_type": 4.0,
    "causes": 3.0,
    "modes": 2.0,
    "period": 1.5,
    "scale": 1.0,
    "cross_mode": 1.0,
}


def _local_similarity(field: str, query_value: Any, case_value: Any) -> float:
    if field in {"causes", "modes"}:
        left, right = set(query_value or []), set(case_value or [])
        return len(left & right) / len(left | right) if left and right else 0.0
    return 1.0 if query_value == case_value else 0.0


def structured_similarity(query: dict[str, Any], material: dict[str, Any]) -> tuple[float, float, dict[str, float]]:
    numerator = 0.0
    comparable_weight = 0.0
    detail = {}
    for field, weight in STRUCTURED_WEIGHTS.items():
        query_value, case_value = query.get(field), material.get(field)
        if query_value in (None, "", [], "unknown") or case_value in (None, "", [], "unknown"):
            continue
        local = _local_similarity(field, query_value, case_value)
        detail[field] = local
        numerator += weight * local
        comparable_weight += weight
    total_weight = sum(STRUCTURED_WEIGHTS.values())
    similarity = numerator / comparable_weight if comparable_weight else 0.0
    coverage = comparable_weight / total_weight
    return similarity, coverage, detail


def _ranks_descending(scores: np.ndarray) -> dict[int, int]:
    order = sorted(range(len(scores)), key=lambda index: (-float(scores[index]), index))
    return {index: rank + 1 for rank, index in enumerate(order)}


@dataclass(frozen=True)
class HybridRetrievalResult:
    material: dict[str, Any]
    fused_score: float
    bm25_score: float
    dense_score: float | None
    structured_score: float
    structured_coverage: float
    ranks: dict[str, int]
    structured_detail: dict[str, float]


class HybridScenarioRetriever:
    """Training-free hybrid retrieval: BM25 + dense embeddings + structured CBR + RRF."""

    def __init__(self, materials: list[dict[str, Any]], model_name: str = "BAAI/bge-small-zh-v1.5", enable_dense: bool = True):
        self.materials = materials
        self.texts = [material_text(item) for item in materials]
        self.bm25 = BM25(self.texts)
        self.model_name = model_name
        self.enable_dense = enable_dense
        self._model = None
        self._embeddings = None

    def _dense_scores(self, query_text: str) -> np.ndarray | None:
        if not self.enable_dense:
            return None
        try:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name, device="cpu")
                self._embeddings = self._model.encode(self.texts, normalize_embeddings=True, show_progress_bar=False)
            query_embedding = self._model.encode([query_text], normalize_embeddings=True, show_progress_bar=False)[0]
            return np.asarray(self._embeddings @ query_embedding, dtype=float)
        except Exception as exc:
            raise RuntimeError(f"dense retrieval unavailable: {exc}") from exc

    def retrieve(self, query: dict[str, Any], query_text: str, top_k: int = 5) -> list[HybridRetrievalResult]:
        bm25_scores = self.bm25.scores(query_text)
        dense_scores = self._dense_scores(query_text)
        structured = [structured_similarity(query, material) for material in self.materials]
        structured_scores = np.asarray([item[0] * item[1] for item in structured], dtype=float)

        rank_sets = {"bm25": _ranks_descending(bm25_scores), "structured": _ranks_descending(structured_scores)}
        if dense_scores is not None:
            rank_sets["dense"] = _ranks_descending(dense_scores)

        results = []
        for index, material in enumerate(self.materials):
            fused = sum(1.0 / (60 + ranks[index]) for ranks in rank_sets.values())
            similarity, coverage, detail = structured[index]
            results.append(
                HybridRetrievalResult(
                    material=material,
                    fused_score=fused,
                    bm25_score=float(bm25_scores[index]),
                    dense_score=None if dense_scores is None else float(dense_scores[index]),
                    structured_score=similarity,
                    structured_coverage=coverage,
                    ranks={name: ranks[index] for name, ranks in rank_sets.items()},
                    structured_detail=detail,
                )
            )
        return sorted(results, key=lambda item: (-item.fused_score, item.material["id"]))[:top_k]
