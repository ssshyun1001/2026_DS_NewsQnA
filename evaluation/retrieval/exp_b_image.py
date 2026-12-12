"""
실험 B (이미지 질문만): 기본 벡터, HyDE, Hybrid, HyDE + Hybrid 비교

골든셋에서 "사진·도표·포스터 속 글자(OCR)로만 답할 수 있는 질문"만 골라
evaluation/retrieval/exp_b_hyde_hybrid.py와 같은 방법으로 검색 방식 4가지를 비교한다.

  방식          검색
  ───────────  ─────────────────────────────────────────
  base          질문 그대로 벡터 검색
  hyde          질문 + HyDE 가상 기사 문장으로 벡터 검색
  hybrid        base 벡터 검색 + BM25 키워드 검색, 기사 단위 RRF
  hyde_hybrid   hyde 벡터 검색 + BM25 키워드 검색, 기사 단위 RRF

이미지 질문: id에 "OCR"이 들어간 질문 + IMAGE_EXTRA_IDS
기본으로 빼는 질문(UNREACHABLE_IDS): 근거 기사가 topic에 없거나 '무관' 판정이라 어떤 방식으로도 검색에 안 나오는 질문.
  --include-unreachable 을 주면 이것도 넣는다 (Recall이 그만큼 낮아짐).

지표: Recall@5, MRR(10위까지), 질문당 평균 검색 시간: exp_b_hyde_hybrid.py와 같다.

실행:
  python evaluation/retrieval/exp_b_image.py                        # 기존 질문 + 다양한 표현 질문 둘 다
  python evaluation/retrieval/exp_b_image.py --dataset original     # 기존 질문만
  python evaluation/retrieval/exp_b_image.py --target 삼전 --limit 3
결과: evaluation/retrieval/results/exp_b_image_날짜시각.json / .csv
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from evaluation.eval_utils import print_table, save_results
from evaluation.retrieval.exp_b_hyde_hybrid import CHUNKS_PER_SEARCH, RANK_DEPTH, RRF_K, run
from evaluation.retrieval.qa_set import load_qa

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results"
DATASETS = {"original": HERE / "qa_set.csv", "varied": HERE / "qa_set_hyde_hybrid_varied.csv"}

IMAGE_EXTRA_IDS = {"APPLEFRUIT001"}          # id에 OCR이 없지만 사진 속 글자로 답하는 질문
# 2026-11-29 DB 기준: 근거 기사가 topic에 없음(OCR001, OCR002, SAMOCR011, SAMOCR012) / '무관' 판정(OCR005)
UNREACHABLE_IDS = {"OCR001", "OCR002", "OCR005", "SAMOCR011", "SAMOCR012"}


def is_image_question(qa_id: str) -> bool:
    return "OCR" in qa_id.upper() or qa_id in IMAGE_EXTRA_IDS


def load_image_items(path: Path, target: str | None, include_unreachable: bool):
    """골든셋에서 이미지 질문 줄만 임시 CSV로 옮겨 읽는다 (나머지 질문의 DB 확인 경고가 섞이지 않게)."""
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames
        rows = [r for r in reader if is_image_question(r.get("id", ""))
                and (include_unreachable or r.get("id") not in UNREACHABLE_IDS)]
    fd, tmp = tempfile.mkstemp(suffix=".csv", prefix=f"image_{path.stem}_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return [x for x in load_qa(Path(tmp), query=target) if x.evidence]
    finally:
        os.remove(tmp)


def main() -> None:
    parser = argparse.ArgumentParser(description="이미지 질문만으로 base / hyde / hybrid / hyde_hybrid 비교")
    parser.add_argument("--target", help="검색어 하나만 비교 (예: 삼전)")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--qa", type=Path, help="직접 지정한 골든셋 CSV (이 안에서 이미지 질문만 고름)")
    source.add_argument("--dataset", choices=("original", "varied", "both"), default="both",
                        help="original: 기존 질문, varied: 다양한 표현, both: 둘 다")
    parser.add_argument("--limit", type=int, help="골든셋마다 앞에서 N개 질문만 실행")
    parser.add_argument("--include-unreachable", action="store_true",
                        help=f"검색에 나올 수 없는 질문도 포함 ({', '.join(sorted(UNREACHABLE_IDS))})")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit은 1 이상이어야 합니다")

    if args.qa is not None:
        datasets = {"custom": args.qa}
    elif args.dataset == "both":
        datasets = dict(DATASETS)
    else:
        datasets = {args.dataset: DATASETS[args.dataset]}
    for path in datasets.values():
        if not path.is_file():
            parser.error(f"골든셋 파일이 없습니다: {path}")

    all_summary, all_rows, setup_by_dataset, ids_by_dataset = [], [], {}, {}
    for name, path in datasets.items():
        items = load_image_items(path, args.target, args.include_unreachable)[:args.limit]
        print(f"\n골든셋 {name}: {path.name}: 이미지 질문 {len(items)}개", flush=True)
        if not items:
            continue
        summary, rows, setup = run(items)
        for row in summary + rows:
            row["dataset"] = name
        all_summary.extend(summary)
        all_rows.extend(rows)
        setup_by_dataset[name] = setup
        ids_by_dataset[name] = [x.id for x in items]
    if not all_rows:
        print("평가할 이미지 질문이 없습니다.")
        return

    print()
    print_table(all_summary, ["dataset", "variant", "questions", "recall@5", "mrr", "avg_seconds"])
    for row in all_rows:
        row["reciprocal_rank"] = round(row["reciprocal_rank"], 3)
        row["seconds"] = round(row["seconds"], 3)
    json_path, csv_path = save_results(
        "exp_b_image", all_summary + all_rows,
        {"rank_depth": RANK_DEPTH, "chunks_per_search": CHUNKS_PER_SEARCH, "rrf_k": RRF_K,
         "bm25_setup_seconds_by_dataset": setup_by_dataset, "target": args.target, "limit": args.limit,
         "include_unreachable": args.include_unreachable, "excluded_ids": [] if args.include_unreachable
         else sorted(UNREACHABLE_IDS), "question_ids": ids_by_dataset,
         "datasets": {name: str(path) for name, path in datasets.items()}},
        results_dir=RESULTS_DIR,
    )
    print(json_path)
    print(csv_path)


if __name__ == "__main__":
    main()
