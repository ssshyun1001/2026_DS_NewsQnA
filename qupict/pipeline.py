"""
DB 파이프라인 묶음: 0~5단계를 topic(검색어 × 고른 의미) 단위로 이어서 실행한다

admin.py(서비스 DB 관리)와 evaluate.py(평가)의 명령들이 이 파일의 함수를 부른다.

  choose_topic(query)        검색어 → LLM 의미 후보에서 고르기 → topic 저장   [0단계, 새 대상 추가]
  stored_topics(query)       DB에 저장된 topic 목록 (일괄 명령의 대상)
  resolve_topic(record)      저장된 topic의 기준을 LLM 의미 후보로 다시 맞춘다 [0단계, LLM 비용은 처음 한 번]
  collect_target / filter / index                                           [1·2·3·4단계, 각 단계 함수 호출]
  topic_status()             topic별 진행 현황 (수집·중복·판정·라벨·청크 수)
  articles_to_label(...)     사람이 정답 라벨을 붙일 기사 목록

의미·별칭·연관어는 LLM이 만든 후보(DB의 query_senses에 캐시)만 쓴다. 사람이 적은 값으로 덮어쓰지 않는다.
각 단계는 "아직 안 한 것만" 처리하므로, 같은 명령을 여러 번 실행해도 안전하고 비용이 다시 들지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from qupict.core import db
from qupict.prepare.collect import CollectResult, collect_to_db
from qupict.prepare.filtering import FilterOutcome, dedup_topic, filter_topic
from qupict.prepare.indexing import IndexResult, index_topic
from qupict.core.schemas import SelectedSense
from qupict.prepare.sense import choose_sense_interactively, load_sense_candidates, select_sense_by_name

DEFAULT_PERIOD_DAYS = 30
LABEL_PER_TARGET = 150          # 대상당 정답 라벨 수: 중복 제거 후 최신 대표 기사 150건
COLLECT_MAX_PER_TARGET = 300    # 대상당 수집 상한: 본문 실패·중복을 빼고도 대표 기사가 150건 남게


# ---------------------------------------------------------------------------
# 대상 = DB에 저장된 topic
# ---------------------------------------------------------------------------

def choose_topic(query: str) -> tuple[int, SelectedSense]:
    """새 대상 추가: LLM 의미 후보(DB 캐시)에서 터미널로 고르고 topic으로 저장한다. (topic id, 고른 의미)"""
    candidates, source = load_sense_candidates(query)
    print(f"[의미 후보] {source}")
    selected = choose_sense_interactively(candidates)
    return db.save_topic(selected), selected


def stored_topics(query: str | None = None) -> list[db.TopicRecord]:
    """DB에 저장된 topic 목록. query를 주면 그 검색어만 (예: "눈" → 눈-날씨, 눈-신체)."""
    records = db.list_topics(query)
    if query and not records:
        raise ValueError(f"DB에 '{query}' 검색어의 topic이 없습니다. 먼저 python admin.py collect {query} 로 추가하세요.")
    return records


def topic_label(record: db.TopicRecord) -> str:
    return f"{record.selected.query} → {record.selected.sense.name}"


def resolve_topic(record: db.TopicRecord) -> tuple[int, SelectedSense]:
    """같은 이름의 의미 후보가 있으면 저장된 기준을 갱신하고, 없으면 기존 기준을 쓴다."""
    candidates, _ = load_sense_candidates(record.selected.query)
    selected = select_sense_by_name(candidates, record.selected.sense.name)
    if selected is None or selected.sense.name != record.selected.sense.name:
        return record.id, record.selected
    return db.save_topic(selected), selected


# ---------------------------------------------------------------------------
# 단계 실행 (topic 하나)
# ---------------------------------------------------------------------------

@dataclass
class CollectTargetResult:
    """collect-all 한 대상의 결과: 수집 + 중복 제거 후 대표 기사 수"""
    collected: CollectResult
    duplicates: int         # 이번 수집에서 새로 중복 표시한 기사 수
    representatives: int    # 중복이 아닌 기사 = 라벨 붙일 후보
    max_articles: int       # 이번 수집 상한

    @property
    def topic_id(self) -> int:
        return self.collected.topic_id

    def summary(self) -> str:
        text = (f"{self.collected.summary()} → 중복 {self.duplicates}건 표시, "
                f"대표 기사 {self.representatives}건")
        if self.representatives < LABEL_PER_TARGET:
            # 수집 상한에 닿았으면 건수를, 그보다 적게 찾았으면 기간을 늘리도록 안내한다.
            hint = "--max를 늘려" if self.collected.searched >= self.max_articles else "--days를 늘려"
            text += (f"  [부족] 라벨 목표 {LABEL_PER_TARGET}건보다 {LABEL_PER_TARGET - self.representatives}건 적음"
                     f" ({hint} 다시 수집하면 이어서 채움)")
        return text


async def collect_target(selected: SelectedSense, period_days: int = DEFAULT_PERIOD_DAYS,
                         max_articles: int = COLLECT_MAX_PER_TARGET) -> CollectTargetResult:
    """수집 → 중복 제거 (임베딩만, LLM 판정 없음). 라벨 붙일 대표 기사가 몇 건인지 같이 돌려준다."""
    collected = await collect_to_db(selected, period_days, max_articles)
    duplicates = await dedup_topic(collected.topic_id, selected.match_terms)
    return CollectTargetResult(collected, len(duplicates), count_representatives(collected.topic_id), max_articles)


async def filter_target(record: db.TopicRecord, redo: bool = False) -> FilterOutcome:
    topic_id, selected = resolve_topic(record)
    return await filter_topic(topic_id, selected, redo=redo)


async def index_target(record: db.TopicRecord, describe_images: bool = True) -> IndexResult:
    return await index_topic(record.id, describe_images=describe_images)


# ---------------------------------------------------------------------------
# 현황 · 라벨링용 조회
# ---------------------------------------------------------------------------

@dataclass
class TopicStatus:
    topic_id: int
    query: str
    sense_name: str
    articles: int          # 이 topic에 연결된 기사
    duplicates: int        # 중복 표시
    unjudged: int          # 중복도 판정도 아직 없음
    rule_irrelevant: int   # 규칙으로 무관
    llm_relevant: int
    llm_irrelevant: int
    llm_hold: int
    labeled: int           # 사람이 정답 라벨을 붙인 기사 (중복 제외)
    to_label: int          # 라벨링 대상 전체 대표 기사 수 (완료분 포함)
    chunked: int           # 청크가 있는 기사


def topic_status() -> list[TopicStatus]:
    return [TopicStatus(r["topic_id"], r["query"], r["sense_name"], *(r[k] for k in (
        "articles", "duplicates", "unjudged", "rule_irrelevant", "llm_relevant", "llm_irrelevant",
        "llm_hold", "labeled", "to_label", "chunked"))) for r in db.topic_status_rows()]


@dataclass
class LabelItem:
    link: str
    title: str
    press: str | None
    pub_date: datetime | None
    search_term: str
    description: str
    content: str


def count_representatives(topic_id: int) -> int:
    return db.representative_count(topic_id)


@dataclass
class PendingWork:
    """수집 뒤 topic에 남은 일 (count_pending). 둘 다 0이면 판정·인덱싱을 건너뛰어도 된다."""
    unjudged: int     # 판정이 없는 기사 수 (중복 기사 포함)
    unindexed: int    # 인덱싱 대상이지만 아직 청크가 없는 대표 기사 수


def count_pending(topic_id: int, statuses: tuple[str, ...] = ("관련", "보류")) -> PendingWork:
    """기사 본문을 읽기 전에 남은 작업을 세어 불필요한 필터링과 인덱싱을 건너뛸 수 있게 한다."""
    return PendingWork(*db.count_pending(topic_id, statuses))


def articles_to_label(topic_id: int, include_labeled: bool = False,
                      limit: int | None = None) -> list[LabelItem]:
    """대표 기사를 발행일 최신순으로 가져온다. 기본값은 아직 라벨이 없는 기사만 포함한다."""
    return [LabelItem(r["link"], r["title"], r["press"], r["pub_date"], r["search_term"],
                      r["description"], r["content"]) for r in db.label_rows(topic_id, include_labeled, limit)]
