"""
QuPicT 서비스 DB 관리

질문에 쓸 기사를 미리 수집·판정·인덱싱한다.
대상(topic)은 검색어와 선택한 의미의 조합이다.

    python admin.py collect 강남 [--days 30] [--max 300]  새 대상 추가: LLM 의미 후보에서 고르기 → 수집 → 중복 제거
    python admin.py collect-all [--days 30] [--max 300]   저장된 대상 모두 다시 수집 (새 기사만 크롤링) → 중복 제거
    python admin.py filter-all  [--redo]                  2·3단계: 규칙 → LLM 판정 → DB 저장
    python admin.py index-all   [--no-images]             4단계: 이미지 설명 → 청크 → 임베딩 → DB 저장
    python admin.py status                                topic별 진행 현황
    python admin.py init-db                               DB 검색 인덱스 만들기 (Firestore, 처음 한 번)

    *-all 명령은 --target으로 검색어를 제한할 수 있다.
    --redo는 기존 기사를 다시 판정한다. 사람이 붙인 정답 라벨은 유지한다.

다른 용도의 실행 파일
    python run.py ...         서비스: 검색어로 질문하기
    python evaluate.py ...    평가: 정답 라벨, 질문 세트, 실험 A·B, 유사도 확인
"""
from __future__ import annotations

import argparse
import asyncio
import sys

from qupict.utils.cli import setup_console
from qupict.core.config import validate_settings

setup_console()

DEFAULT_PERIOD_DAYS = 30


def _for_each_target(query: str | None, title: str, step) -> None:
    """한 대상이 실패해도 나머지는 계속 처리하고 마지막에 실패 목록을 출력한다."""
    from qupict.pipeline import stored_topics, topic_label

    records = stored_topics(query)
    if not records:
        print("DB에 대상(topic)이 없습니다. 먼저 python admin.py collect 강남 처럼 대상을 추가하세요.")
        return
    print(f"{title}: 대상 {len(records)}개\n")
    failed = []
    for i, record in enumerate(records, 1):
        try:
            result = asyncio.run(step(record))
            print(f"[{i}/{len(records)}] {topic_label(record)} → {result.summary()}")
        except Exception as e:
            failed.append(topic_label(record))
            print(f"[{i}/{len(records)}] {topic_label(record)} → 실패: {type(e).__name__}: {str(e)[:150]}")
    print(f"\n완료 (실패 {len(failed)}개{': ' + ', '.join(failed) if failed else ''})")


def _collect_title(days: int, max_articles: int) -> str:
    from qupict.pipeline import LABEL_PER_TARGET
    return f"수집 → 중복 제거 (최근 {days}일, 대상당 최대 {max_articles}건, 라벨 목표: 대표 기사 {LABEL_PER_TARGET}건)"


def cmd_collect(query: str, days: int, max_articles: int | None = None) -> None:
    from qupict.prepare.collect import build_search_terms
    from qupict.pipeline import COLLECT_MAX_PER_TARGET, choose_topic, collect_target
    validate_settings()
    max_articles = COLLECT_MAX_PER_TARGET if max_articles is None else max_articles
    _, selected = choose_topic(query)
    print(f"\n{_collect_title(days, max_articles)}")
    print(f"검색어 → {build_search_terms(selected)}")
    result = asyncio.run(collect_target(selected, days, max_articles))
    print(f"{selected.query} → {selected.sense.name} → {result.summary()}")


def cmd_collect_all(query: str | None, days: int, max_articles: int | None = None) -> None:
    from qupict.pipeline import COLLECT_MAX_PER_TARGET, collect_target, resolve_topic
    validate_settings()
    max_articles = COLLECT_MAX_PER_TARGET if max_articles is None else max_articles
    _for_each_target(query, _collect_title(days, max_articles),
                     lambda r: collect_target(resolve_topic(r)[1], days, max_articles))


def cmd_filter_all(query: str | None, redo: bool) -> None:
    from qupict.pipeline import filter_target
    _for_each_target(query, "필터링" + (" (처음부터 다시)" if redo else " (새 기사만)"),
                     lambda t: filter_target(t, redo=redo))


def cmd_index_all(query: str | None, describe_images: bool) -> None:
    from qupict.pipeline import index_target
    _for_each_target(query, "인덱싱" + ("" if describe_images else " (이미지 설명 없이)"),
                     lambda t: index_target(t, describe_images=describe_images))


def cmd_status() -> None:
    from qupict.pipeline import LABEL_PER_TARGET, topic_status

    rows = topic_status()
    if not rows:
        print("아직 DB에 topic이 없습니다. python admin.py collect 강남 또는 python run.py로 수집하세요.")
        return
    print(f"{'id':>3} {'검색어 → 의미':<28} {'기사':>4} {'중복':>4} {'미판정':>5} {'규칙무관':>7} "
          f"{'관련':>4} {'무관':>4} {'보류':>4} {'대표':>4} {'라벨':>9} {'청크':>4}")
    for r in rows:
        name = f"{r.query} → {r.sense_name}"[:28]
        print(f"{r.topic_id:>3} {name:<28} {r.articles:>4} {r.duplicates:>4} {r.unjudged:>5} {r.rule_irrelevant:>7} "
              f"{r.llm_relevant:>4} {r.llm_irrelevant:>4} {r.llm_hold:>4} {r.to_label:>4} "
              f"{f'{r.labeled}/{LABEL_PER_TARGET}':>9} {r.chunked:>4}")
    print(f"대표 = 중복이 아닌 기사, 라벨 = 정답 라벨 수 / 대상당 목표 {LABEL_PER_TARGET}건 (최신 대표 기사부터)")


def cmd_init_db() -> None:
    from qupict.core.db import init_db
    for line in init_db():
        print(line)
    print("Firestore 인덱스는 처음 만들 때 몇 분 걸립니다 (GCP 콘솔 → Firestore → 색인에서 상태 확인).")
    print("컬렉션(테이블)은 따로 만들 필요 없이 처음 저장할 때 생깁니다.")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python admin.py", description="QuPicT 서비스 DB 관리")
    sub = p.add_subparsers(dest="command", required=True)

    def add_collect_options(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--days", type=int, default=DEFAULT_PERIOD_DAYS, help="최근 며칠 (기본 30)")
        # --max를 생략하면 수집 함수에서 공통 기본값을 적용한다.
        parser.add_argument("--max", type=int, default=None, dest="max_articles",
                            help="대상당 최대 기사 수 (기본 300: 중복을 빼고 대표 기사 150건이 남게)")

    one = sub.add_parser("collect", help="새 대상 추가: 의미 고르기 + 수집 + 중복 제거")
    one.add_argument("query", nargs="+", help="검색어 (예: 강남)")
    add_collect_options(one)

    c = sub.add_parser("collect-all", help="저장된 대상 모두 다시 수집 + 중복 제거")
    c.add_argument("--target", help="이 검색어만 (예: 강남)")
    add_collect_options(c)

    f = sub.add_parser("filter-all", help="저장된 대상 필터링")
    f.add_argument("--target")
    f.add_argument("--redo", action="store_true", help="판정을 지우고 처음부터 다시 (정답 라벨은 유지)")

    ix = sub.add_parser("index-all", help="저장된 대상 인덱싱")
    ix.add_argument("--target")
    ix.add_argument("--no-images", action="store_true", help="이미지 설명 없이 (LLM 비용 0)")

    sub.add_parser("status", help="topic별 진행 현황")
    sub.add_parser("init-db", help="DB 검색 인덱스 만들기 (Firestore 복합 · 벡터 인덱스)")
    return p


def main(argv: list[str] | None = None) -> None:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    if args.command == "collect":
        cmd_collect(" ".join(args.query), args.days, args.max_articles)
    elif args.command == "collect-all":
        cmd_collect_all(args.target, args.days, args.max_articles)
    elif args.command == "filter-all":
        cmd_filter_all(args.target, args.redo)
    elif args.command == "index-all":
        cmd_index_all(args.target, not args.no_images)
    elif args.command == "status":
        cmd_status()
    elif args.command == "init-db":
        cmd_init_db()


if __name__ == "__main__":
    main()
