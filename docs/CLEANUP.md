# 코드 정리 목록 (2026-11-27 확인, 12-06 갱신, 12-07 완료 확인)

> **12-07**: 상의 항목을 빼면 이 목록의 할 일은 모두 끝났습니다. 남은 상의 항목(`20261112_expA_llm_verdict_reasons.csv`)과
> 이 문서를 지울지는 [DISCUSSION.md](DISCUSSION.md) B-1 · B-3에서 정합니다.
> 12-07에 `evalset/` · `experiments/`가 `evaluation/`으로, `qupict/` 파일이 역할별 폴더(`core/` · `prepare/` · `answer/` · `utils/`)로 바뀌어서,
> 아래 경로는 새 위치로 고쳐 두었습니다.

불필요한 파일 · 코드를 정리하기 전에 팀이 같이 보는 체크리스트입니다.
확인 방법: git에 올라간 모든 파일을 대상으로 import · 파일 이름 참조를 검색했고, 깨진 import는 없습니다.
**서비스 코드(`qupict/`, `web.py`, `run.py`, `admin.py`, `web/`)에는 지울 파일이 없습니다.** 정리 대상은 실험 · 예전 코드 쪽입니다.

정리한 뒤에는 꼭 `python tests/run_offline.py`로 확인해 주세요.

---

## 1. 지워도 되는 파일

| 파일 | 이유 | 같이 할 일 |
| --- | --- | --- |
| `old/` 4개 (`_common.py`, `debug_similarity.py`, `eval_filter.py`, `eval_retrieval.py`) | 어디서도 import하지 않음. 다른 코드의 "여기서 옮겼다" 주석에만 이름이 남아 있음. 기능은 `evalset/` · `experiments/`로 옮겨짐 | `evaluation/filtering/build_labeled_set.py` · `evaluation/retrieval/similarity.py` 주석, `docs/STRUCTURE.md`의 `old/` 설명 정리 |
| `tests/offline/check_old.py` | `old/`만 시험함 | 테스트가 19 → 18묶음 → README · PROGRESS 숫자 수정 |
| `tools/migrate_supabase_to_firestore.py` | Supabase → Firestore 이전용 일회성 도구. 이전은 끝났고 `psycopg`가 requirements에 없어 지금은 실행도 안 됨 | README 구조 · `.dockerignore`의 `tools/` 줄 정리 |
| `evaluation/retrieval/qa_set_hyde_hybrid.csv` | `qa_set.csv`와 **내용이 완전히 같음** (BOM · 줄바꿈만 다름) | `exp_b_hyde_hybrid.py`가 `qa_set.csv`를 읽도록 바꾼 뒤 삭제 |
| `evaluation/filtering/results/exp_a_filtering_20261111_0009.csv/json` | 3개 검색어만 라벨링했을 때의 중간 결과. 최종 결과는 `20261113_expA_filtering_6methods` | 없음 |

## 2. 정해야 할 파일 (12-06 결정)

| 파일 | 상황 | 결정 |
| --- | --- | --- |
| `evaluation/filtering/results/20261112_expA_llm_verdict_reasons.csv` | 어디서도 읽거나 언급하지 않음. 실험 A의 사람 라벨 · 모델 판정 · 판정 근거 표 (279행). 만든 스크립트는 없음 | 팀원과 이야기한 뒤 삭제 |
| `evaluation/filtering/results/llm_cache.json` | 실험 A를 다시 돌릴 때 LLM 비용을 0으로 만드는 캐시 | 유지 |
| `evaluation/retrieval/results/20261116_expB_retrieval_base_hyde_multiquery` · `20261116_expB_retrieval_base_hyde_reranker` | PROGRESS 실험 B 표 / README Reranker 수치의 출처 | 유지 |
| `evaluation/retrieval/exp_b_hyde_hybrid.py` | 최종 검색 방식을 정한 실험. BM25를 직접 구현(`BM25Index`, `tokens`, `fuse`)해서 `qupict/answer/bm25.py`와 겹침 | 유지. 실험 당시 코드 그대로 둔다 (`exp_b_image.py`도 이 파일을 씀) |
| `evaluation/benchmark.py` | 11-10 속도 측정 도구 | 유지. Firestore 기준으로 고침 (설명 · 5단계 DB 왕복, 예전 코드 호환 부분 삭제) |
| `evaluation/filtering/check_dedup.py` | 중복 제거 확인용 단독 도구 | 유지 |

## 3. 파일 안에서 정리할 코드

| 위치 | 내용 | 상태 |
| --- | --- | --- |
| `web.py` `_open_from_db` | 만들기만 하고 안 쓰는 `when` 변수, 바로 아래 `log(f"...")`의 불필요한 `f` | 완료 |
| `web/app.js` 상태 줄 | `DB에 저장된 기사 N건으로 먼저 답합니다.` → `11월 16일까지 수집한 기사로 먼저 답합니다.` (서버가 `db_collected`로 날짜를 보냄) | 완료 |
| `qupict/core/db.py` `close_pool()` | 예전 PostgreSQL 호환용 빈 함수, 호출하는 곳 없음 | 완료 |
| `qupict/prepare/ocr.py` `uses_gpu()` | 호출하는 곳 없음 | 완료 |
| `qupict/core/db.py` `save_image_description` · `save_chunks` | 테스트만 부름. 테스트를 `save_image_descriptions` · `save_chunks_many`로 바꾸고 삭제 | 완료 |
| `qupict/utils/concurrency.py` 맨 위 주석 | Supabase 기준 설명 → Firestore 기준. `DB_PARALLEL = 4`는 다시 재지 않고 그대로 둠 | 완료 |
| 메모리 모드 (`retrieve_relevant_articles`) | DB 설정이 없을 때만 쓰도록 바꿈 (`run.py --memory`, 웹 `memory` 요청 삭제). 검색에 LLM을 쓰지 않게 HyDE · Multi-Query 기본값을 끔. 서비스(DB 모드)는 그대로 Hybrid | 완료 |
| `requirements.txt` `pyyaml` | import하는 곳 없음 | 완료 |

## 4. 설정

| 위치 | 내용 | 상태 |
| --- | --- | --- |
| `.dockerignore` | 로컬 가상환경 폴더 `venv/` 추가 (Cloud Build는 git 기준이라 배포에는 영향 없음) | 완료 |

---

## 체크리스트

- [x] 1. 지워도 되는 파일 삭제 + 같이 할 일
- [x] 2. 정해야 할 파일 결정 (`20261112_expA_llm_verdict_reasons.csv`만 팀원과 이야기한 뒤 삭제)
- [x] 3. 코드 정리
- [x] 4. `.dockerignore`에 `venv/` 추가
- [x] `python tests/run_offline.py` 통과 확인 (18묶음)
- [x] README · PROGRESS의 테스트 수 · 폴더 구조 갱신 (12-07 확인: PROGRESS 18묶음, README 폴더 구조에 `old/` · `tools/` 없음)
