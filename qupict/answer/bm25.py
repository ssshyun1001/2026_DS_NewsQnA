"""
[5단계] 하이브리드 검색의 키워드(BM25) 쪽 + 두 순위 합치기(RRF)

  BM25    검색 대상 청크(topic · 판정 관련/보류, 발행일 기간)를 형태소(kiwi)로 나눠 키워드 점수를 매긴다.
          토큰 = 체언·용언·외국어·숫자·어근, k1 = 1.2, b = 0.75
  RRF     벡터 순위와 BM25 순위를 Reciprocal Rank Fusion으로 합친다: 점수 = Σ 1 / (RRF_K + 순위)

BM25 인덱스는 topic마다 메모리에 만들어 두고, 검색 대상 청크 수가 바뀌면(새 기사 인덱싱 · 이미지 글자 추가 · 판정 변경) 다시 만든다.
"""
from __future__ import annotations

import math
import threading
from collections import Counter
from datetime import datetime
from typing import Optional

RRF_K = 60
BM25_K1 = 1.2
BM25_B = 0.75
_TOKEN_TAGS = ("N", "V", "SL", "SN", "XR")     # 체언 · 용언 · 외국어 · 숫자 · 어근


def tokens(text: str) -> list[str]:
    """BM25에 쓰는 토큰 (실험 exp_b_hyde_hybrid.tokens와 같은 규칙)."""
    from qupict.prepare.filtering import get_kiwi

    return [t.form.casefold() for t in get_kiwi().tokenize(text or "") if t.tag.startswith(_TOKEN_TAGS)]


class BM25Index:
    """청크(db.ChunkHit) 목록으로 만든 BM25 인덱스."""

    def __init__(self, hits: list):
        self.docs: list[tuple[object, Counter, int]] = []
        frequencies: Counter = Counter()
        total = 0
        for h in hits:
            terms = tokens(f"{h.article.title} {h.content}")
            counts = Counter(terms)
            self.docs.append((h, counts, len(terms)))
            frequencies.update(counts.keys())
            total += len(terms)
        n = len(self.docs)
        self.average_length = total / n if total else 1.0
        self.idf = {term: math.log1p((n - f + 0.5) / (f + 0.5)) for term, f in frequencies.items()}

    def rank(self, question: str, limit: int, since: Optional[datetime] = None,
             until: Optional[datetime] = None) -> list:
        """키워드 점수가 양수인 청크를 반환한다. 기간을 지정하면 발행일이 없는 청크는 제외한다."""
        terms = sorted(set(tokens(question)).intersection(self.idf))
        if not terms:
            return []
        scored = []
        for h, counts, length in self.docs:
            if since is not None:
                pub = h.article.pub_date
                if pub is None or pub < since or pub > until:
                    continue
            norm = BM25_K1 * (1 - BM25_B + BM25_B * length / self.average_length)
            score = sum(self.idf[t] * c * (BM25_K1 + 1) / (c + norm) for t in terms if (c := counts[t]))
            if score > 0:
                scored.append((score, h))
        scored.sort(key=lambda x: -x[0])                     # 안정 정렬: 동점이면 저장 순서
        return [h for _, h in scored[:limit]]


def rrf_fuse(*rankings: list) -> list:
    """같은 기사 링크와 내용은 한 청크로 합산한다.
    중복 청크는 먼저 받은 결과를 남겨 벡터 유사도를 보존한다."""
    scores: dict[tuple[str, str], float] = {}
    first: dict[tuple[str, str], tuple[int, object]] = {}
    for ranking in rankings:
        for rank, h in enumerate(ranking, 1):
            key = (h.article.link, h.content)
            scores[key] = scores.get(key, 0.0) + 1.0 / (RRF_K + rank)
            if key not in first:
                first[key] = (len(first), h)
    return [first[key][1] for key in sorted(scores, key=lambda key: (-scores[key], first[key][0]))]


# ---------------------------------------------------------------------------
# topic별 인덱스 (메모리 캐시)
# ---------------------------------------------------------------------------

_cache: dict[tuple[int, tuple[str, ...]], tuple[int, BM25Index]] = {}
_lock = threading.Lock()


def topic_index(topic_id: int, statuses: tuple[str, ...]) -> BM25Index:
    """대상과 판정 조건별로 인덱스를 보관하고, 검색 대상 청크 수가 달라지면 다시 만든다."""
    from qupict.core import db

    key = (topic_id, tuple(statuses))
    count = db.count_search_chunks(topic_id, statuses)
    cached = _cache.get(key)
    if cached is not None and cached[0] == count:
        return cached[1]
    with _lock:                                   # 잠금을 기다리는 동안 다른 요청이 인덱스를 만들었을 수 있다.
        cached = _cache.get(key)
        if cached is not None and cached[0] == count:
            return cached[1]
        index = BM25Index(db.search_chunk_rows(topic_id, statuses))
        _cache[key] = (count, index)
        return index


def search(topic_id: int, question: str, limit: int, period_days: Optional[int] = None,
           statuses: tuple[str, ...] = ("관련", "보류")) -> list:
    """topic 안에서 질문 키워드(BM25)로 청크를 최대 limit개 찾는다 (점수 높은 순)."""
    from qupict.core import db

    since, until = db._window(period_days, None)
    return topic_index(topic_id, statuses).rank(question, limit, since, until)
