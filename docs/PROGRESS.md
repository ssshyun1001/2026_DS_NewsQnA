# QuPicT 개발 로그

날짜별로 무엇을 바꿨고, 왜 바꿨고, 무엇을 확인했는지 쌓아 두는 기록입니다. **새 항목은 맨 위에 추가합니다.**
설치 · 실행 방법과 프로젝트 소개는 [README](../README.md), DB 저장 형태는 [DBstructure.md](DBstructure.md), 팀이 정해야 할 것은 [DISCUSSION.md](DISCUSSION.md)에 있습니다.

---

## 지금 상태 (2026-12-07)

| 영역 | 상태                                                                                         |
| --- |--------------------------------------------------------------------------------------------|
| 파이프라인 | ① 의미 구분 → ② 수집 → ③ 중복 제거 · 규칙/LLM 판정 → ④ 청크 · OCR · 임베딩 → ⑤ 이슈 Top 5 → ⑥ Hybrid 검색 + 근거 답변 |
| LLM | 학교 팩트챗 Gateway, 채팅 `gemini-3.5-flash-lite`, 임베딩 `text-embedding-3-small`(1536차원)           |
| DB | Google Cloud Firestore (GCP `qupict`, 서울 리전 `asia-northeast3`) + 벡터 검색                     |
| 검색 | Hybrid (벡터 + BM25, RRF) 사용. HyDE · Multi-Query · Reranker는 실험 비교용. DB가 없으면 메모리 버전(벡터만) |
| 웹 | `python web.py`, Cloud Run 배포 (main merge 시 자동), 최소 0 · 최대 1 인스턴스                          |
| 코드 구조 | `qupict/core` · `prepare` · `answer` · `utils` (역할별), 실험은 `evaluation/`                                 |
| 평가 | 실험 A(필터링, 라벨 988건) `evaluation/filtering/`, 실험 B(검색, 골든셋 87문항) `evaluation/retrieval/`    |
| 테스트 | `python tests/run_offline.py` 18묶음                                                         |

### 남은 일

- [ ] **팀 상의**: [DISCUSSION.md](DISCUSSION.md) (배포 사이트 OCR 방식, Hybrid의 유사도 기준, 요청 제한, 답변의 일반 지식, CI, 버그 담당)
- [ ] **불필요한 코드 정리**
  - 지운 것: `old/` · `check_old.py` · `tools/migrate_supabase_to_firestore.py`(11-27), `requirements.txt`의 `pyyaml` · `web.py` 안 쓰는 `when` 변수 · `db.close_pool()` · `ocr.uses_gpu()` · `db.save_image_description` · `db.save_chunks`(12-06), `concurrency.py` 주석 Firestore 기준으로 수정(12-06)
  - 결과 파일: `evaluation/filtering/results/20261112_expA_llm_verdict_reasons.csv`는 팀원과 이야기한 뒤 삭제. 나머지는 유지 (11-27 "코드 정리 목록" 2번 → 12-07부터 `docs/DISCUSSION.md` B-3에서 상의)
- [ ] **GCP 설정**: Artifact Registry 정리 규칙(최근 2개만), $1 예산 알림, Cloud Run에 남은 `DATABASE_URL` · `POSTGRES_PASSWORD` 지우기
- [ ] **골든셋에서 검색으로 못 맞추는 30문항**: 그대로 둘지 / 빼고 평가할지 / 그 의미 topic을 다시 수집할지. isplus 근거 줄은 CSV 의미 수정
- [ ] **`서울여자대학교` 수집**: 골든셋 31문항이 이 검색어
- [ ] **중복 제거 `noun` 기준**: 제목 고유명사가 검색어뿐이면 유사도 1.0 → noun 계산에서 검색어 · 별칭 빼기 검토
- [ ] **유사도 기준 0.5 유지 여부**: `python evaluate.py sim`으로 0.4 / 0.45 / 0.5 비교
- [ ] 언론사 기사 본문 · 이미지 수집 허용 여부 확인

---

## 2026-12-10: CLEANUP.md · STRUCTURE.md의 경과 기록을 이 로그로 합침, DBstructure.md

- `docs/CLEANUP.md`(코드 정리 목록)의 내용을 2026-11-27 항목 아래 "코드 정리 목록"으로 옮기고 파일은 삭제 ([DISCUSSION.md](DISCUSSION.md) B-1)
- CLEANUP.md를 가리키던 곳(이 로그의 "남은 일" · 12-06 제목, README `docs/` 설명, DISCUSSION B)을 고침
- `docs/STRUCTURE.md`에서 지난 경과만 옮기고, STRUCTURE.md에는 지금 구조 설명만 남김
  - "기존 파일 → 새 파일" 표 → 2026-11-04 ~ 06 항목
  - "DB 담당에게: 0단계에서 저장할 값" (PostgreSQL 시절 제안) → 2026-11-07 항목 "팀 공용 DB"
  - 예전 "검증 키워드" 자리를 의미 이름이 대신한다는 설명 → 2026-11-09 항목 "JSON 라벨링"
  - 제목의 "(실험 전까지)", "웹사이트와 실험은 나중에 추가합니다", "(2026-11-16에 없앰)" · "(2026-11-16 Supabase에서 옮김)" 같은 날짜 꼬리표 삭제 (해당 기록은 11-16 항목에 이미 있음)
- **`docs/STRUCTURE.md` → `docs/DBstructure.md`** ([DISCUSSION.md](DISCUSSION.md) B-2)
  - DB 구조 문서로만 남기고 `qupict/core/db.py` 기준(Firestore)으로 다시 씀: 연결 · 컬렉션 7개(`counters` · `topic_keys` 포함)의 필드 · 문서 id 규칙 · 인덱스 3개 · 검색이 DB를 쓰는 방법 · 정해 둔 규칙 · 한도
  - GCP 콘솔(Firestore Studio)에서 컬렉션 7개의 문서를 하나씩 열어 필드 이름 · 형식이 `db.py`와 같은지, 인덱스 3개가 있는지 확인함 (다른 점 없음).
    콘솔에서만 보이는 값(표준 버전 · 예약 백업 사용 안 함, 인덱스 항목 수 · 크기, `counters/topics.next = 73`)을 추가
  - 폴더 구조와 "실행"(`run.py senses / collect / filter / index`, 지금은 없는 명령)은 README와 겹치거나 오래돼서 뺌
  - README `docs/` 설명 · DB 설계 접기 부분, 이 로그 맨 위 안내를 새 파일 이름으로 고침
- **README 프로젝트 구조**: git에 올라간 실제 파일 기준으로 다시 정리. 루트 파일(`requirements.txt` · `Dockerfile` · `.env.example`), `web/` · `evaluation/` 안 파일, 결과 파일 이름 규칙 추가.
  12-08에 지운 `tests/`(`b50dc75`)는 구조와 "시작하기" 표에서 뺌

## 2026-12-07: 코드 검토, qupict · 실험 폴더 · 결과 파일 정리, 팀 상의 목록

- **코드 전체 검토** → 팀이 정할 것과 버그를 [DISCUSSION.md](DISCUSSION.md)에 정리
  - 가장 중요한 것: 배포 사이트는 `IMAGE_TEXT=off`라서 **새 기사의 사진은 OCR하지 않음** (DB에 이미 있는 OCR · VLM 결과만 씀). README 소개와 다름
  - OCR 측정 (로컬 PC, CPU만): Kiwi + EasyOCR 최고 메모리 약 1.75GB, 이미지 1장 CPU 스레드 1개 26~28초 · 12개 7~9초.
    대부분 글자 위치 찾기(detect) 단계. 배포 사양(2GiB · CPU 1개)에서는 켜기 어려움 → 방식 결정은 DISCUSSION A-1
  - 버그(DISCUSSION C): LLM 판정 무한 재시도(`filtering.llm_verify`, 12-10에 다시 묻기 최대 25회 · 넘으면 '무관'으로 고침), 괄호 없는 "기사 N"도 인용으로 셈(`qa._CITE_RE`), 서버 메모리 캐시가 계속 늘어남
- **CLEANUP.md 확인**: 상의 항목(`20261112_expA_llm_verdict_reasons.csv`)을 빼면 할 일 모두 끝남. 마지막 체크리스트(README · PROGRESS 테스트 수 · 폴더 구조)도 실제로는 끝나 있어서 체크함
- **실험 폴더 재구성**: `evalset/` · `experiments/` → `evaluation/` 하나로
  - 예전 구분은 대체로 필터링 / 검색이었지만 `check_dedup.py`(중복 제거 = 필터링 단계)가 `experiments/`에 있었고,
    `common.py`는 두 실험이 같이 쓰고, `benchmark.py`는 전체 단계 속도를 잼
  - `evaluation/filtering/` = 실험 A (정답 라벨 · `exp_a_filtering.py` · `check_dedup.py`)
  - `evaluation/retrieval/` = 실험 B (질문 세트 · `exp_b_*.py` · `similarity.py`)
  - `evaluation/common.py` · `evaluation/benchmark.py` = 공용
  - 결과 폴더 `results` · `results_hyde_hybrid` · `results_image` 세 개 → `evaluation/retrieval/results/` 하나. 중복 확인 md는 `evaluation/filtering/results/`
  - import(`evaluation.filtering…` · `evaluation.retrieval…` · `evaluation.common`), 프로젝트 폴더 찾기(`parents[2]`), 결과 저장 위치, `.dockerignore`, 스크립트 실행 예시 수정.
    `exp_b_hyde_hybrid.py`는 import · 경로 줄만 바꾸고 실험 내용은 그대로
- **`qupict/` 역할별 폴더**: 파일 17개를 용도에 따라 나눔. 파일 이름과 내용은 그대로, import 경로만 바뀜 (`from qupict.db` → `from qupict.core.db` 등)

| 폴더 | 파일 | 역할 |
| --- | --- | --- |
| `qupict/core/` | `config` · `schemas` · `llm` · `db` | 설정 · 데이터 형태 · LLM · DB 연결 |
| `qupict/prepare/` | `sense` · `collect` · `filtering` · `indexing` · `ocr` · `hot` | 뉴스 준비 ①~⑤ |
| `qupict/answer/` | `retrieval` · `bm25` · `qa` | 질문 답변 ⑥ |
| `qupict/utils/` | `concurrency` · `timing` · `cli` | 도우미 |
| `qupict/` | `pipeline` | admin 일괄 처리 |

  - **팀원 주의**: 예전 경로로 import하는 브랜치는 이 변경을 받은 뒤 import를 고쳐야 함. 고치는 중인 `qupict/` 파일이 있으면 merge 때 충돌 가능
  - 실행 확인: 모듈 17개 import, `run.py` · `admin.py` · `evaluate.py` · 실험 스크립트 `--help`, `web.py`를 켜서 화면 · `/api/info` · 정적 파일 응답 확인
- **결과 파일 이름**: `날짜_실험_무엇을_기법` 형식으로 (내용을 열어 확인한 뒤 정함, 영문만)

| 예전 | 지금 |
| --- | --- |
| `exp_a_filtering_20261113_0456` | `20261113_expA_filtering_6methods` |
| `verdict_reasons_20261112.csv` | `20261112_expA_llm_verdict_reasons.csv` |
| `check_dedup_삼전_기업_삼성전자_20261115_0002.md` | `20261115_dedup_check_samsung.md` |
| `check_dedup_서울여대_서울여자대학교_20261115_0000.md` | `20261115_dedup_check_seoul_womens_univ.md` |
| `exp_b_retrieval_20261116_0026` | `20261116_expB_retrieval_base_hyde_multiquery` |
| `exp_b_retrieval_20261116_1624` | `20261116_expB_retrieval_base_hyde_reranker` (안의 `multi` · `both` 열이 실제로는 Reranker) |
| `exp_b_hyde_hybrid_1794813749204542500_20261116_1622` | `20261116_expB_retrieval_base_hyde_bm25hybrid_2qsets` |
| `exp_b_image_20261129_1452` | `20261129_expB_image_questions_base_hyde_bm25hybrid` |
| `exp_b_image_20261129_1447` | `20261129_expB_image_questions_base_hyde_bm25hybrid_repro` (재현성 확인용) |
| `exp_b_image_결과.md` | `20261129_expB_image_questions_report.md` |

  - `llm_cache.json`은 코드가 이 이름으로 읽어서 그대로. json 안의 `"experiment"` 값과 예전 경로는 실험 기록이라 그대로
  - 앞으로 새로 돌리는 실험은 아직 예전 방식 이름(`exp_b_image_날짜시각` 등)으로 저장됨
- **문서**: 이 로그의 예전 항목도 파일 경로는 새 위치로 바꿈(링크가 깨지지 않게). STRUCTURE.md는 폴더 구조 부분만 `evaluation/` 기준으로 고침 (나머지 정리는 DISCUSSION B-2)
- 확인: `python tests/run_offline.py` 18묶음 통과, 실험 스크립트 7개 · `evaluate.py`를 `--help`로 직접 실행, 기본 경로(질문 세트 · 정답 라벨 · LLM 캐시 · 결과 폴더)가 모두 있는 파일을 가리킴

### 코드 주석 정리: 개발 기록은 이 로그로

코드 주석에는 **지금 동작과 그 이유**만 남기고, 측정값 · 날짜 · "예전에는…" 같은 경과는 아래로 옮김. 동작은 바뀌지 않음 (주석 · docstring만 수정, 14개 파일 약 120줄 → 100줄).

- **지운 종류**
  - 측정 경과 ("측정 2026-11-1X: …")와 바꾸기 전 값 ("4 → 8", "예전 0.2", "예전: 제한 없음 = 10분")
  - 리팩터링 때 남긴 "결과는 예전과 같다" · "예전과 같은 묶음" 류의 보증 문구 (`indexing` · `filtering` · `llm` · `retrieval` · `collect`)
  - `db.py`의 PostgreSQL 대조 ("예전 COALESCE", "예전 ON CONFLICT DO NOTHING", "예전 ORDER BY … NULLS LAST", "예전 UPDATE", 맨 위 "예전 PostgreSQL 테이블 → Firestore")
  - "(예전 방식)" 꼬리표 (`web.py` `/api/ask`, `run.py` 메모리 버전, `collect.py` 해석 프로세스)
- **남긴 것**: 옛 환경변수 호환(`DEDUP_SIMILARITY_THRESHOLD`, `DESCRIBE_IMAGES=1`), SSL 검사를 끄는 이유, `resp.content.read(n)`가 이미지를 자르는 문제, Windows `__main__` 주의, 정규식 예시 문장, `bm25.py`의 실험 결과 표(서비스가 Hybrid를 쓰는 근거)
- **아직 그대로**: 사람 · 결정 경위(`web.py` "교수님 피드백", `run.py` "팀 결정(2026-11-13)"), `retrieval.py`의 HyDE · Multi-Query 설명, `filtering.llm_verify`의 항상 빈 두 번째 반환값(12-10부터는 LLM 무응답으로 '무관' 처리한 기사 목록을 돌려줌). 따로 정리할 항목

주석에서 옮긴 기록 (측정 날짜순):

| 날짜 | 위치 | 기록 |
| --- | --- | --- |
| 11-09 | `collect` 검색어 단독 | 검색어 단독도 섞던 때 강남 → 방송인 강남 300건 중 100건이 "강남" 단독 검색 결과 |
| 11-10 | `config.image_text` | "삼성" 기사 100건: LLM 이미지 설명(vlm) 39장에 60초 = 준비 시간 89초 중 67% |
| 11-10 | `indexing.IMAGE_CONCURRENCY` | 이미지 설명 8장 22초. 기다림이 대부분이라 동시 요청 4 → 8 |
| 11-10 | `collect` HTML 해석 | 기사 91건: BeautifulSoup 해석 한 건 평균 77ms, 합 7.0초 (다운로드는 동시라 2~3초). 스레드로 옮기면 7.0 → 12.1초로 느려져서 프로세스로 나눔 |
| 11-10 | `collect.CRAWL_CONCURRENCY` | 처음 받는 기사 100건 중 10% 정도가 3초 넘게 걸림 (처음 접속하는 사이트, 두 번째는 0.3초 안쪽). 동시 8개면 느린 다운로드가 자리를 막아서 24개로 |
| 11-10 | `indexing.build_article_chunks` | 기사마다 임베딩 요청을 차례로 → 동시에. 모든 청크를 한 요청에 몰면 값이 최대 0.004 달라져서 기사 단위 묶음 유지 |
| 11-10 | `filtering` | LLM 동시 요청 4 → 8. 판정 3조회를 동시에 (DB 연결 1.6초씩 3번 → 한 번 정도). LLM 판정에서 보류는 한 번도 나오지 않아 없앰 |
| 11-11 | `collect.CRAWL_CONCURRENCY` | 24개일 때 자리 기다림(중앙 0.45초)이 다운로드(중앙 0.28초)보다 김. 257건: 24개 3.3~3.8초 → 64개 2.7~3.5초 (100건은 오차 범위) |
| 11-11 | `collect.CRAWL_PAGE_TIMEOUT_SECONDS` | 기사 257건: 본문을 가져온 요청 중 가장 느린 것 1.93초. 가끔 한 건이 멈춰 전체가 1.3 → 10.9초가 되어 페이지 제한 시간 5초 |
| 11-11 | `collect._lenient_ssl_context` | 257건 중 실패 13건, 그중 7건이 SSL (인증서 검증 5건, 연결 협상 2건). 느슨한 설정으로 7건 모두 본문을 가져옴 |
| 11-11 | `collect` 본문 선택자 | 프라임경제는 본문 영역을 못 찾아 61자만, bnt뉴스는 0자였음 → 선택자 추가 |
| 11-11 | `collect.download_images` | `resp.content.read(n)`으로 1200×995 JPEG가 16KB로 잘려 OCR · 이미지 해석 실패 → 끝까지 나눠 읽도록 |
| 11-11 | `config.llm_timeout_seconds` | 제한이 없을 때(10분 × 3번) 동시 8개 임베딩 40건 중 1~2건이 답 없어 준비가 수십 분 멈춤. 정상 응답: 임베딩 0.7~4.6초(100건 한 요청이 가장 김), LLM 판정(8건) 2~3초, 짧은 질문 1초 안팎 → 15초 (최장 정상 응답의 약 3배, 3번 실패 시 약 46초) |
| 11-13 | `config.relevance_similarity_threshold` | 0.2 → 0.5 (팀 결정). 방송인 강남 질문에서 관련 청크 유사도 0.48~0.70 |
| 11-14 | `collect.SEARCH_TIMEOUT_SECONDS` | 정상이면 검색 요청 18개 합 약 0.8초. 10초면 멈춘 요청 하나가 최대 약 33초만 붙잡음 (멈춤 경위는 11-14 "1단계 멈춤 수정") |
| 11-14 | `retrieval.with_subject` | 방송인 강남, HyDE 없이: "최근 근황은?" 0.24 → "강남 최근 근황은?" 0.52, "와이프가 누군데?" 0.26 → 0.37 |
| 11-14 | `retrieval.search_topic` | 이전 대화가 있을 때 검색어를 붙이면 HyDE · 변형 질문이 "강남의 직업"으로 바꿔 써서 빗나감 |
| 11-14 | `pipeline.count_pending` | 할 일 0건이어도 `filter_topic` · `index_topic`이 topic 전체를 불러와 각각 1.5초 안팎 (방송인 강남 55건) |
| 11-14 | `hot.MAX_SENTENCE_CHARS` | 애플 · 강남 · 당근 · 서울여대 Top 5 후보: 첫 문장 대부분 120자, 긴 것 160자. 150자로 두었더니 "조승래 … 세미나를 연다."가 빠져서 180 |
| 11-14 | `hot.LENGTH_PENALTY` | 당근 1위 묶음: 0.5(√)면 "거래완료 건수는 약 2.7배 증가했다."(주어 없음), 0.3이면 "모델 Y의 문의자 수는 … 2.9배 늘었다." |
| 11-14 | `hot._CAPTION_RE` | "©" 문장을 통째로 빼던 때, 당근 1위 묶음에서 리드(점수 5.60, 가장 높음)가 빠지고 세 번째 문장이 뽑힘 |
| 11-14 | `hot._SENTENCE_END_SPLIT_RE` | 서울여대 3위 묶음: 리드가 꺾쇠 제목과 묶여 "~다."로 끝나지 않아 빠지고 "조 의원이 주최하고 …"가 뽑힘 |
| 11-15 | `collect` 직접 입력 의미 | 연관어 조합을 다 넣으면 서울여대 검색 결과가 절반 가까이를 채움 → 한 번만 섞음 |
| 11-15 | `sense.CUSTOM_NAME_MAX_CHARS` | LLM이 줄인 이름 "서울여자대학교"가 LLM 후보와 같아져 topic 9의 수집 · 판정과 기준을 덮어씀 → 사용자가 쓴 설명을 이름으로 |
| 11-16 | `web.py` 같은 topic 준비 대기 | 3명이 동시에 같은 대상을 준비할 때 각자 다시 수집하면 25 · 38 · 40초 → 먼저 시작한 준비를 기다림 |
| 11-16 | `web.py` Top 5 | 3명 동시 Top 5 요약 약 12초 → 별도 스레드로 |

## 2026-12-06: 코드 정리 (11-27 "코드 정리 목록" 2~4번)

- **지운 코드**: `web.py`의 안 쓰는 `when` 변수, `db.close_pool()`, `ocr.uses_gpu()`, 테스트만 쓰던 `db.save_image_description` · `db.save_chunks`(테스트는 `save_image_descriptions` · `save_chunks_many`로 바꿈), `requirements.txt`의 `pyyaml`
- **화면 상태 줄**: DB 기사로 먼저 답할 때 `DB에 저장된 기사 N건으로 먼저 답합니다.` → `11월 16일까지 수집한 기사로 먼저 답합니다.` (`/api/jobs` 응답에 `db_collected` 추가)
- **메모리 모드**: DB 설정(`FIRESTORE_PROJECT`)이 없을 때만 씀. `run.py --memory`와 웹 `memory` 요청 삭제. 검색에 LLM을 쓰지 않게 `retrieve_relevant_articles`의 HyDE · Multi-Query 기본값을 끔 (서비스 DB 모드는 그대로 Hybrid)
- **`evaluation/benchmark.py`**: Firestore 기준으로 설명 · DB 왕복 단계 수정, 질문은 `qa_set.csv`, 예전 코드 호환 부분 삭제
- **`concurrency.py`**: 맨 위 주석을 Firestore 기준으로. `DB_PARALLEL = 4`는 다시 재지 않고 그대로 둠
- **유지하기로 한 것**: `exp_b_hyde_hybrid.py`(실험 당시 코드 그대로), `llm_cache.json`, 실험 B 결과 파일. `20261112_expA_llm_verdict_reasons.csv`는 팀원과 이야기한 뒤 삭제
- **기타**: `.dockerignore`에 `venv/`, 코드 · 문서의 이모지와 `—` 줄표 정리
- 확인: `python tests/run_offline.py` 18묶음 통과

## 2026-11-27: README 전면 수정, 채팅 모델 표기 통일

- **README** (`2690402`, `885b2ee`)
  - `2690402`: 웹 질문 시점 설명, 여러 사용자 동시 사용, 실험 A 표 마지막 열 "무관 유입률" → "LLM 호출 수"(2-b 126 · 제안 115), 환경변수(`LLM_TIMEOUT_SECONDS` · `EMBED_TIMEOUT_SECONDS`), 실행 명령 옵션, 오프라인 테스트 19묶음, 폴더 구성
  - `885b2ee`: 팀이 쓴 프로젝트 설명(개요 · 기획 의도 · 프로젝트 내용 ①~⑥ · 성과 및 기대효과) 기준으로 다시 구성. "알려진 한계와 다음 단계" 삭제
  - 실험 B 표: Multi-Query 빼고 base / HyDE / Reranker / HyDE + Reranker / Hybrid / HyDE + Hybrid, 정제된 질문 · 다양한 형태 질문(구어체로 바꿔 쓴 같은 질문) 두 기준
    - Reranker 값은 `evaluation/retrieval/results/20261116_expB_retrieval_base_hyde_reranker`의 `multi`(→ Reranker) · `both`(→ HyDE + Reranker). 근거: "rerank 결과 지표만 업로드" 커밋이고, 당시 stash의 reranker 코드가 Multi-Query 자리에 rerank를 넣는 구조, multi 시간 2.37초가 실제 Multi-Query(7.3초)와 다름
  - 수치 정리: Precision 0.412 → 0.585 = **+17.3%p**, F1 0.584 → 0.718 = **+13.4%p**, Recall 1.0 → 0.929 = −7.1%p, 다양한 형태 질문 Recall@5 0.299 → 0.621(+32.2%p) · MRR 0.279 → 0.502
- **`.env.example`**: `OPENAI_CHAT_MODEL` `claude-haiku-5-5` → `gemini-3.5-flash-lite` (실제 서비스 모델과 맞춤)
- **PROGRESS.md**: 팀 공유용 안내 문서 → 날짜별 개발 로그로 재구성 (이 문서)
- PROGRESS ↔ git 대조: 11-19~27 커밋 내용 · 날짜와 문서 기록이 일치함을 확인

### 코드 정리 목록 (11-27 작성, 12-06 갱신, 12-07 완료 확인)

예전 `docs/CLEANUP.md`의 내용입니다 (12-10에 이 로그로 옮기고 파일은 삭제). 경로는 12-07 구조 변경 뒤의 새 위치로 적었습니다.
상의 항목(`20261112_expA_llm_verdict_reasons.csv`)을 빼면 모두 끝났고, 그 항목은 [DISCUSSION.md](DISCUSSION.md) B-3에서 정합니다.

- 불필요한 파일 · 코드를 정리하기 전에 팀이 같이 보던 체크리스트
- 확인 방법: git에 올라간 모든 파일을 대상으로 import · 파일 이름 참조를 검색. 깨진 import는 없음
- **서비스 코드(`qupict/`, `web.py`, `run.py`, `admin.py`, `web/`)에는 지울 파일이 없음.** 정리 대상은 실험 · 예전 코드 쪽
- 정리한 뒤에는 `python tests/run_offline.py`로 확인

**1. 지워도 되는 파일**

| 파일 | 이유 | 같이 할 일 |
| --- | --- | --- |
| `old/` 4개 (`_common.py`, `debug_similarity.py`, `eval_filter.py`, `eval_retrieval.py`) | 어디서도 import하지 않음. 다른 코드의 "여기서 옮겼다" 주석에만 이름이 남아 있음. 기능은 `evalset/` · `experiments/`로 옮겨짐 | `evaluation/filtering/build_labeled_set.py` · `evaluation/retrieval/similarity.py` 주석, `docs/STRUCTURE.md`의 `old/` 설명 정리 |
| `tests/offline/check_old.py` | `old/`만 시험함 | 테스트가 19 → 18묶음 → README · PROGRESS 숫자 수정 |
| `tools/migrate_supabase_to_firestore.py` | Supabase → Firestore 이전용 일회성 도구. 이전은 끝났고 `psycopg`가 requirements에 없어 지금은 실행도 안 됨 | README 구조 · `.dockerignore`의 `tools/` 줄 정리 |
| `evaluation/retrieval/qa_set_hyde_hybrid.csv` | `qa_set.csv`와 **내용이 완전히 같음** (BOM · 줄바꿈만 다름) | `exp_b_hyde_hybrid.py`가 `qa_set.csv`를 읽도록 바꾼 뒤 삭제 |
| `evaluation/filtering/results/exp_a_filtering_20261111_0009.csv/json` | 3개 검색어만 라벨링했을 때의 중간 결과. 최종 결과는 `20261113_expA_filtering_6methods` | 없음 |

**2. 정해야 할 파일 (12-06 결정)**

| 파일 | 상황 | 결정 |
| --- | --- | --- |
| `evaluation/filtering/results/20261112_expA_llm_verdict_reasons.csv` | 어디서도 읽거나 언급하지 않음. 실험 A의 사람 라벨 · 모델 판정 · 판정 근거 표 (279행). 만든 스크립트는 없음 | 팀원과 이야기한 뒤 삭제 (DISCUSSION B-3) |
| `evaluation/filtering/results/llm_cache.json` | 실험 A를 다시 돌릴 때 LLM 비용을 0으로 만드는 캐시 | 유지 |
| `evaluation/retrieval/results/20261116_expB_retrieval_base_hyde_multiquery` · `20261116_expB_retrieval_base_hyde_reranker` | PROGRESS 실험 B 표 / README Reranker 수치의 출처 | 유지 |
| `evaluation/retrieval/exp_b_hyde_hybrid.py` | 최종 검색 방식을 정한 실험. BM25를 직접 구현(`BM25Index`, `tokens`, `fuse`)해서 `qupict/answer/bm25.py`와 겹침 | 유지. 실험 당시 코드 그대로 둔다 (`exp_b_image.py`도 이 파일을 씀) |
| `evaluation/benchmark.py` | 11-10 속도 측정 도구 | 유지. Firestore 기준으로 고침 (설명 · 5단계 DB 왕복, 예전 코드 호환 부분 삭제) |
| `evaluation/filtering/check_dedup.py` | 중복 제거 확인용 단독 도구 | 유지 |

**3. 파일 안에서 정리할 코드**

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

**4. 설정**

| 위치 | 내용 | 상태 |
| --- | --- | --- |
| `.dockerignore` | 로컬 가상환경 폴더 `venv/` 추가 (Cloud Build는 git 기준이라 배포에는 영향 없음) | 완료 |

**체크리스트**

- [x] 1. 지워도 되는 파일 삭제 + 같이 할 일
- [x] 2. 정해야 할 파일 결정 (`20261112_expA_llm_verdict_reasons.csv`만 팀원과 이야기한 뒤 삭제)
- [x] 3. 코드 정리
- [x] 4. `.dockerignore`에 `venv/` 추가
- [x] `python tests/run_offline.py` 통과 확인 (18묶음)
- [x] README · PROGRESS의 테스트 수 · 폴더 구조 갱신 (12-07 확인: PROGRESS 18묶음, README 폴더 구조에 `old/` · `tools/` 없음)

## 2026-11-19: 답변 안내에서 기사 수 빼기

**한 줄 요약**: DB 기사로 먼저 답할 때 안내 문구에서 "N건"을 뺐습니다. 기능은 그대로입니다.

| 커밋 | 바뀐 것 |
| --- | --- |
| `40397b0` 질문하기 출력 문구 수정 | `web.py` `_open_from_db` 진행 로그: `DB에 저장된 기사 66건 (마지막 수집 …)으로 지금 먼저 답합니다. …` → `새 기사 수집 · 정리가 끝나면 그 기사까지 넣어 답합니다.` |
| `f841327` web 작동 시 몇건의 기사 안내 제거 | `Basis.payload()` 답변 위 시점 줄: `… DB에 저장해 둔 기사 66건을 참고한 답변입니다.` → `… DB에 저장해 둔 기사를 참고한 답변입니다.` + 1문항만 돌린 HyDE · Hybrid 시험 결과 파일(`…_20261116_1547.csv/json`) 삭제 |

- 남은 것: `web/app.js:234` 상태 줄의 "N건", `_open_from_db`의 안 쓰는 `when` 변수 (위 "남은 일")

## 2026-11-18: DB에 저장된 기사로 먼저 답하기 + 참고한 기사 시점 표시 (교수님 피드백)

`32d3341`. 11-16의 "3번 과정이 모두 끝난 뒤에만 답하기"를 바꿈.

| 경우 | 동작 |
| --- | --- |
| DB에 질문 가능 기사(관련 · 보류 + 청크 + 기간 안)가 있음 | 준비 시작 약 0.5초 뒤부터 그 기사로 답함. 답변 위: `11월 17일 10:33까지 수집해 DB에 저장해 둔 기사를 참고한 답변입니다. 새 기사는 아직 모으는 중입니다.` (노란 막대) |
| 먼저 답하는 중인데 DB에 답할 내용이 없음 (검색 0개 · 인용 없는 답) | 답을 보여 주지 않고 `wait` → 새 기사를 저장한 뒤 자동으로 다시 물음. 다른 질문은 막지 않음 |
| DB에 질문 가능 기사가 없음 | 3번 과정이 끝난 뒤 답함. 그동안 적은 질문은 차례로 답함 |
| 3번 과정 끝 (이미지 글자 읽기까지) | 같은 대화를 이어서 새 기사까지 참고. 답변 위: `11월 18일 10:59에 새로 모은 기사까지 참고한 답변입니다.` (남색 막대) |

- **"언제"의 기준**: 먼저 답할 때는 topic의 `last_collected_at`, 준비 뒤에는 준비가 끝난 시각. 모두 한국 시간 (Cloud Run은 UTC)
- **코드** (`web.py`)
  - `_open_from_db`: 준비와 동시에 돌며 DB 기사 수를 세고, 있으면 세션을 먼저 엶 (11-16에 지웠던 함수를 다시 넣음)
  - `Basis`: 답변 근거 시점 (`stage` "db" / "fresh"). `/api/ask`, `/api/ask/stream` 첫 줄, `/api/jobs`에 함께 보냄
  - `NotInDbYet`: 검색 0개면 LLM을 안 부름. Hybrid는 단어만 겹쳐도 청크를 찾아와 "0개"가 드물어서, 답변에 **`(기사 N)` 인용이 하나도 없으면** 답할 내용이 없던 것으로 봄. 그래서 먼저 답하는 동안은 스트리밍하지 않고 다 만든 뒤 한 번에 보냄
  - 준비가 끝나면 새 세션을 만들지 않고 `stage`만 "fresh"로 → 앞 대화 유지
- **화면** (`web/app.js`, `web/style.css`): `state.fresh`(새 기사까지 들어가면 풀리는 약속)로 `wait` 온 질문을 다시 물음. 시점 줄은 `.basis`
- **확인 (로컬, 엔비디아 7일)**: 0.5초에 DB 기사로 열림 → 수집 중 질문에 DB 기사로 답함 → 준비 완료 26.1초 → 다음 질문은 "새로 모은 기사까지" 표시 (같은 대화)
- 테스트: `check_web.py` 2 · 5번을 새 동작으로 바꿈, 19묶음 통과. 터미널(`run.py`)은 그대로
- 문서: PROGRESS에 GCP 설정 · 여러 사용자 동시 사용 반영 (`b8d9d46`)

## 2026-11-16: DB 이전, Hybrid 검색, Cloud Run 배포, 여러 사용자, 웹 디자인

### DB: Supabase(PostgreSQL + pgvector) → Google Cloud Firestore (`27fb996`)

- **왜**: 웹이 가끔 DB를 못 불러옴. Supabase가 싱가포르(`ap-southeast-1`)라 서울 Cloud Run과 멀고(연결 약 1.4초 · 왕복 약 80ms), 세션 풀러 동시 연결 한도(약 15)에 걸릴 수 있었음
- **위치**: Firestore `(default)`, 서울 `asia-northeast3`, Native · Standard. 동시 연결 한도 없음, 1주일 안 써도 안 멈춤
- **속도** (로컬 → 서울): 문서 읽기 약 66ms, 벡터 검색 약 0.1~0.2초
- **비용**: 무료 한도 하루 읽기 5만 · 쓰기 2만 · 저장 1GiB. 질문 1번 ≈ 읽기 100~250
- **코드**: `qupict/core/db.py`를 Firestore로 다시 씀 (함수 이름 · 인자 그대로). 흩어져 있던 SQL 조회(현황 · 남은 일 세기 · Top 5 · 실험용)도 `db.py` 함수로 모음. `schema.sql` · `docker-compose.yml` 삭제
- **벡터 검색**: `find_nearest`(코사인, 정확한 KNN). 청크의 `search_keys`("topic id:판정")와 발행일로 거른 뒤 찾음. 유사도 = 1 − 거리 (pgvector 값과 같음)
- **데이터 이전**: `tools/migrate_supabase_to_firestore.py`로 6,355건 (임베딩 · topic id 그대로). 14개 topic 모두 벡터 검색 결과가 예전과 같은 청크 · 같은 순서(유사도 차 0.0001 이하)
- **바뀐 값**: `image_id` 숫자 → 문자열(`"기사키/이미지키"`), `DATABASE_URL` → `FIRESTORE_PROJECT=qupict`, 실험 B 엔진 이름 `pgvector` → `db`
- **인증**: 조직 정책상 서비스 계정 키를 만들 수 없어 본인 Google 계정(`gcloud auth application-default login`)으로. Cloud Run은 서비스 계정에 `Cloud Datastore 사용자` 역할

### 검색: Hybrid만 쓰기 (`17aa229`, `63ff6e7`, `e1ab303`)

실험 `evaluation/retrieval/exp_b_hyde_hybrid.py` (골든셋 87문항)

| 방식 | 정제된 질문 Recall@5 | 정제된 질문 MRR | 다양한 형태 질문 Recall@5 | 다양한 형태 질문 MRR | 질문당 시간 |
| --- | ---: | ---: | ---: | ---: | ---: |
| base | 0.333 | 0.280 | 0.299 | 0.279 | 0.93초 |
| HyDE | 0.402 | 0.337 | 0.379 | 0.340 | 2.38초 |
| **hybrid** | **0.609** | **0.508** | **0.621** | **0.502** | **0.93초** |
| HyDE + hybrid | 0.598 | 0.501 | 0.621 | 0.489 | 2.39초 |

- 같은 날 Reranker(벡터 후보 15개를 LLM이 0~10점으로 다시 매김)도 비교: 정제된 질문 기준 Recall@5 0.402 · MRR 0.334 · 2.37초, HyDE + Reranker 0.448 · 0.372 · 2.59초 (`b124991`, `20261116_expB_retrieval_base_hyde_reranker`의 multi · both 자리). Hybrid보다 낮고 느려서 채택 안 함
- **결정**: hybrid가 가장 정확하고 가장 빠름. 서비스(웹 · `run.py`)는 HyDE · Multi-Query 없이 Hybrid만
- **검색 순서** (`retrieval.search_topic`)
  ```text
  질문 (검색어가 없으면 앞에 붙임: "근황은?" → "강남 근황은?")
    ① 벡터 검색   뜻이 비슷한 청크 (유사도 0.5 미만 버림)
    ② 키워드 검색 질문 단어(kiwi 형태소)가 많이 · 드물게 겹치는 청크 (BM25)
    ③ RRF        청크 점수 = Σ 1 / (60 + 순위)
    → 상위 5개 청크로 답변
  ```
- **파일**: `qupict/answer/bm25.py` 새로 추가, `retrieval.py` 기본값 Hybrid, `db.py`에 `search_chunk_rows` · `count_search_chunks`, `web.py`는 준비 끝나면 `warm_up_search`로 키워드 인덱스를 미리 만듦, `exp_b_retrieval.py`에 `hybrid` 추가
- **확인** (방송인 강남 "강남이 괌에서 무슨 일을 했어?"): 벡터만 1개 → Hybrid 5개. 키워드 인덱스 처음 약 7초, 이후 질문 약 1.4초
- **알아 둘 점**
  - 키워드 인덱스는 topic마다 서버 메모리. 검색 대상 청크 수가 바뀌면 자동으로 다시 만듦. 실패하면 벡터 결과만으로 답함
  - 실험은 기사 단위로 합쳤고 서비스는 청크 단위로 합침. 키워드로만 찾은 청크는 유사도 기준(0.5)을 안 거침
  - 이어지는 질문은 검색에 이전 대화를 안 씀 (예전엔 HyDE가 봤음). 답변 LLM에는 그대로 들어감
  - kiwi가 "괌" 같은 짧은 지명을 명사로 못 잡을 때가 있음
  - 예전 방식: `search_topic(..., use_hybrid=False)`(벡터만), `use_hyde=True`

### 실험 B 결과: 팀 골든셋 118문항 (`20261116_expB_retrieval_base_hyde_multiquery`)

- 118문항 중 87문항 평가 (31문항은 `서울여자대학교` 미수집). 87문항 중 **30문항은 검색으로 맞출 수 없음** (근거 기사가 그 topic에 '관련' · '보류'로 없음)
  - 다른 의미 topic에 '무관'으로만 12건 (예: `기업 Apple` 기사가 `과일 사과`에 무관), 다른 검색어 topic 2건, CSV 의미가 다른 듯 1건(isplus), DB에 없음 2건
- 벡터 검색만 비교 (Hybrid 이전)

| 방식 | 87문항 Recall@5 | 87문항 MRR | 검색 가능 57문항 Recall@5 | 57문항 MRR | 질문당 시간 |
| --- | ---: | ---: | ---: | ---: | ---: |
| base | 0.345 | 0.293 | 0.526 | 0.447 | 2.4초 |
| HyDE | 0.448 | 0.381 | 0.684 | 0.582 | 3.6초 |
| Multi-Query | 0.402 | 0.339 | 0.614 | 0.518 | 7.3초 |
| both | 0.460 | 0.386 | 0.702 | 0.589 | 8.8초 |

- topic별(57문항): 과일 사과 15/15, 삼성전자 10/12는 잘 됨. 방송인 강남 5/11, 기업 Apple 3/7은 약함 (비슷한 기사가 많아 근거 기사가 밀리는 것으로 추정)

### 배포: Google Cloud Run (`86863ba`)

- 주소: https://qupict-920254012527.asia-northeast3.run.app
- Render 무료(512MB)에서는 Kiwi(약 500MB) 때문에 502 → 메모리를 정할 수 있는 Cloud Run(2GiB)으로. 로컬 docker 측정 최고 약 750MB
- main merge → Cloud Build가 `Dockerfile`로 빌드 · 배포 (5~10분). 환경변수: `.env` 값 + `FIRESTORE_PROJECT=qupict` + `IMAGE_TEXT=off`(OCR은 torch 포함 약 1.5GB라 끔)
- GCP 설정 (11-18 기준)

| 항목 | 값 | 이유 |
| --- | --- | --- |
| 리전 | 서울 `asia-northeast3` | Firestore와 같은 리전 |
| 메모리 · CPU | 2GiB · 1 | Kiwi 때문에 512MB 부족 |
| 결제 방식 | 인스턴스 기반 (CPU 항상 할당) | 응답을 보낸 뒤에도 준비 작업이 돌아야 함 |
| 최소 인스턴스 | **0** (1 → 0) | 안 쓰면 꺼져서 무료 한도 안. 대신 첫 접속이 느림 |
| 최대 인스턴스 | **1** | 작업 · 대화를 서버 메모리에 두므로 2대면 "작업 없음"이 됨 |
| 요청 시간 제한 | 600초 | |

### 여러 사용자 동시 사용 (`0bfd94a`, `d32df76`, `6bd43ff`)

- Top 5는 따로 돌려 준비를 막지 않음. Kiwi는 서버 시작 때 한 번만 로딩
- LLM · 임베딩 연결을 작업(이벤트 루프)마다 따로 씀 (같이 쓰면 "Connection error"). 서버 전체 LLM 동시 호출 12개까지
- 같은 검색어를 여러 명이 동시에 준비하면 한 명만 준비하고 나머지는 결과를 같이 씀. 의미 후보 만들기도 한 번만
- 페이지를 나가거나 새로 검색하면 그 사용자의 작업 · 대화를 서버 메모리에서 지움 (`POST /api/leave`), 1시간 안 쓴 것도 지움
- 화면 파일은 매번 새 버전인지 확인 (배포 뒤 예전 화면 방지)
- `#34` 충돌 해결 때 준비가 두 번 돌던 문제 수정 (`6bd43ff`)
- 확인 (배포 사이트, 11-17): "엔비디아" 준비 28.5초, 수집 1번, 답변 정상

### 웹 화면 · 질문 시점

- **질문은 3번 과정이 모두 끝난 뒤에 답함** (`b95892e`): 11-14의 "저장된 기사로 바로 답하기"를 없앰 (`_open_from_db`, `early` 삭제) → 11-18에 시점 표시 방식으로 다시 넣음
  - DB 재사용은 그대로. 측정(방송인 강남 30일): 준비 완료 3.5초 → 이미지 글자 읽기 끝 7.6초
  - 이미지 글자 읽기가 실패해도 질문은 열림. `IMAGE_TEXT=off`면 "준비 완료" 직후 열림
- **디자인** (`829b52e`, `24bd954`, `019e91c`, `4485e24`, `ae411b7`): 주요 색 SWU BLUE `#101077`, ★ Top 5만 SWU YELLOW. 제목 왼쪽 로고, 탭 · 아이폰 아이콘(`icon-32.png`, `icon-180.png`). 다크 모드는 진한 남색 바탕 + 흰 동그라미 위 로고. 휴대폰(600px 이하)은 입력칸 세로 배치, 입력 글자 16px(아이폰 확대 방지). 1번 카드도 입력칸 위 · 버튼 아래, 숫자 칸 화살표 제거
- 4번 질문하기의 "(이미지까지 완료)" 문구 삭제 (`c81ce0b`)

### 그 밖에

- 실험 C(답변 신뢰성 비교) 코드와 `exp-c` 명령 삭제 (`882e59f`)
- 로고 · 검색 성능 평가 결과 · 데이터셋 업로드 (`21de411`), README v1 · v2 (`4966087`, `a631d7c`)

## 2026-11-15: 중복 제거 규칙 변경, 의미 후보 쌓기, 직접 입력 의미 개선

### 중복 제거: "하나만 넘어도" → "4개 중 2개 이상" (`5858103`)

- 이유: `or`일 때 삼전 검색에서 관련 없는 기사까지 묶임
- `DEDUP_RULE`: `and`(전부) / `or`(1개) / 숫자 k(k개 이상). k가 기준 수보다 크면 기준 수로 줄임

| 설정 | 전 | 후 |
| --- | --- | --- |
| `DEDUP_TITLE_THRESHOLD` | 0.7 | 0.8 |
| `DEDUP_CONTENT_THRESHOLD` | 0.7 | 0.8 |
| `DEDUP_NOUN_THRESHOLD` | 0.3 | 0.4 |
| `DEDUP_JACCARD_THRESHOLD` | 0.5 | 0.6 |
| `DEDUP_PASSAGE_WINDOW` | ±1문장 | ±2문장 |
| `DEDUP_RULE` | `or` | `2` |

- 새 설정으로 삼전 · 강남 · 서울여대를 다시 확인하지는 않음 (`check_dedup.py`로 확인 필요)

### 의미 후보: "기타" 직접 입력 저장 + 많이 고른 순 (`85a8318`)

- 저장 위치는 DB `query_senses` (파일 대신 DB: 여러 사람이 동시에 써도 한 곳에 쌓이고, `topics.sense_id`와 이어져 있음)

| 상황 | 동작 |
| --- | --- |
| "기타"로 새 설명 입력 | LLM이 정리한 의미를 `is_custom`으로 저장 → 다음부터 후보로 나옴 |
| 같은 설명 재입력 / 저장된 직접 입력 선택 | LLM 없이 저장된 의미 사용 |
| 의미를 고를 때마다 | `use_count + 1`, `last_used_at` (`sense.remember_selection` → `db.record_sense_use`, 뒤에서 기록) |
| 후보 순서 | 많이 고른 순 → LLM 순위 → 직접 입력 (직접 입력은 3개까지, `MAX_SAVED_CUSTOM`) |

- 배제어(다른 의미)는 LLM 후보만 씀. 직접 입력은 LLM 후보보다 넓은 대상일 때가 많아 배제어로 쓰면 원하는 기사를 걸러 버림
- 직접 입력 의미를 저장할 때 포함 후보(`includes`)도 저장

### 직접 입력한 의미는 사용자의 설명 기준으로 (`9acc2be`)

- 문제: "서울여대" + 기타 "서울 소재 여자대학교"로 찾으면 서울여자대학교 기사만 나옴
- 이름은 사용자 설명 그대로, 여러 대상을 묶은 의미면 각각의 이름(이화여대, 숙명여대 …)을 별칭으로 → 검색 · 규칙 필터 통과
- LLM 후보 중 찾는 대상에 포함되는 것(`includes`)은 '다른 의미'로 두지 않음
- 결과 (네이버 100건): 이화여대 20, 성신여대 16, 숙명여대 15, 덕성여대 15, 동덕여대 14, 서울여대 3
- 답변 · 질문 앞 이름은 `SelectedSense.subject_name`. 새 함수 `sense.select_described_sense`, `describe_custom_sense`

### 웹 · 골든셋

- Top 5 "비슷한 기사 N건 ▸" 펼치기, 화면 파일을 `index.html` · `style.css` · `app.js`로 분리 (`318a7f6`)
- **골든셋 CSV**: `evaluation/retrieval/qa_set.yaml` 삭제, 실험이 CSV를 바로 읽음
  - 열: `query`, `question` 필수 / `sense`, `answer`, `evidence`(`;`로 여러 개), `id`. 한글 열 이름 · cp949도 읽음
  - 읽을 때 DB로 확인: 의미 이름이 달라도 맞춰 찾음, 근거가 이미지 주소면 기사 link로, 중복 기사면 대표 기사 link를 더함
  - `python evaluate.py` 명령 없이 실행하면 번호 메뉴

## 2026-11-14: 웹 · 질문 개선 (교수님 피드백), 중복 제거 개선

면담 피드백: "DB 저장 · 불러오기가 느려 질문이 끊기고 DB를 쓰는 의미가 안 보인다", "앞 질문 맥락이 안 이어진다", "LLM 의존도가 높아 보인다".

### DB 재사용이 보이게 (`7036696`)

- **저장된 기사로 바로 답하기**: 예전에 준비한 검색어 · 의미면 수집을 기다리지 않고 DB 기사로 질문을 받음. 측정(방송인 강남) 약 13초 → 1.1초 (11-16에 없앴다가 11-18에 다시 넣음)
- **할 일 없는 단계 건너뛰기**: 판정 · 인덱싱할 기사 수를 먼저 세고(`pipeline.count_pending`, 약 0.2초) 0건이면 안 부름. 예전엔 각 단계가 기사 전체를 불러와 1.5초씩 걸림. 측정(당근 다시 준비) **20.1초 → 5.2초**
- 로그 줄마다 경과 시간, "DB 재사용 N건 + 새로 저장 M건" 표시

### 앞 대화 기억 (`7036696`)

- 최근 질문 · 답변 2개를 답변 프롬프트 `[이전 대화]`와 검색 문장 만들기(당시 HyDE · Multi-Query)에 넣음 (`qa.history_text`)
  - 예: "와이프가 누군데?" → 이상화 / "그 사람 직업은 뭐야?" → 이상화의 직업으로 답함
- 첫 질문에 검색어가 없으면 앞에 붙여 검색 (`retrieval.with_subject`). "최근 근황은?" 유사도 0.24 → "강남 최근 근황은?" 0.52
- 한계: 유사도가 0.5 근처(0.46~0.54)인 질문은 실행마다 근거를 찾기도, 못 찾기도 함

### 1단계 멈춤 수정 (`83328c3`)

- 네이버 검색에 제한 시간이 없어 aiohttp 기본 300초 → 한 요청이 멈추면 5분 넘게(재시도 시 최대 약 15분) 멈춤
- 요청마다 10초(`collect.SEARCH_TIMEOUT_SECONDS`), 응답 없는 검색어만 빼고 계속

### 많이 보도된 기사 Top 5 (`6c25478`, `8e6c6d4`)

- 중복이 가장 많이 묶인 대표 기사 5건: 제목(원문 링크) · 한 줄 요약 · 언론사 · 날짜 · 비슷한 기사 수
- **한 줄 요약에 LLM을 안 씀**: 대표 기사 앞 5문장 중 같은 묶음의 다른 기사들도 쓴 명사(Kiwi)를 가장 많이 담은 문장. Top 5 전체에 흔한 단어는 IDF로 낮춤
- 측정: 5개 topic에서 LLM 0번, 요약 0.6~0.7초 (Kiwi 첫 로딩 약 1.8초)
- 웹의 고정 첫 질문(전체 요약, LLM)은 없앰

### 중복 제거 개선 (`4d56048`, `b3a05b3`)

| 기준 | 비교하는 것 |
| --- | --- |
| `title` | 제목 임베딩 |
| `content` | **검색어가 들어간 문단** 임베딩 (예전: 본문 앞 5문장) |
| `noun` | 제목의 드문 고유명사 겹침 (TF-IDF) |
| `jaccard` | **새로 추가.** 제목 + 검색어 문단의 글자 3-gram 자카드 |

- 본문에 줄바꿈이 없어서 "검색어 · 별칭이 든 문장 ± k문장"을 문단으로 봄 (최대 2000자). 검색어가 없으면 앞 N문장 (라벨셋 988건 중 100건)
- 중복 제거에는 LLM을 안 씀 (임베딩 · kiwipiepy · 글자 계산). 같은 입력이면 항상 같은 결과
- 발행일 기준("3일 이상 차이면 중복 아님")은 넣었다가 뺌 (서울여대 입시 기사에서 맞지 않음)
- 함수가 검색어 목록(`selected.match_terms`)을 받도록 바뀜. `Article.lead_embedding` → `passage_embedding`
- **확인 스크립트** `evaluation/filtering/check_dedup.py`: 검색 · 크롤링 → 중복 제거 → 묶인 기사 / 안 묶인 기사를 터미널과 `evaluation/filtering/results/check_dedup_*.md`로 (DB 저장 · LLM 없음)
- **확인 결과** (방송인 강남, 서울여대): content는 대체로 맞게 묶음(같은 사안 0.7~0.83). 잘못 묶인 건 대부분 `noun` 하나 때문 (강남 40건 중 17, 서울여대 42건 중 18). 제목 고유명사가 검색어뿐이면 noun 유사도 1.0. 같은 사안이 여러 묶음으로 쪼개지기도 함 (디올 CEO 이화여대 학위식 6묶음) → 11-15 규칙 변경으로 이어짐

## 2026-11-13: 판정 · 답변 개선, 라벨링 9개 검색어 완료

- **LLM 판정에서 보류 없애기** (`c2f386f`): 응답을 관련 / 무관 두 값으로 제한, "애매해도 더 가까운 쪽" 규칙. DB · 검색의 '보류'는 예전 판정 · 사람 라벨과 맞추려고 그대로 둠. 평가셋 279건에서 판정 못 한 기사 0건
- **답변 · 판정 개선** (`bbeb841`)
  - 답변 프롬프트에 `[검색 대상]`을 넣어 주어 없는 질문도 그 대상으로 답함 ("아내가 누구야?" → "강남의 아내는 …")
  - 근거를 못 찾으면 "○○부터 △△까지의 기사 중에서는 …"으로 기간을 밝힘
  - LLM이 답하지 않은 기사는 1건씩 다시 물음 (당시엔 답할 때까지 횟수 제한 없음 → 12-10부터 최대 25회, 넘으면 '무관'으로 판정)
  - 중복 기사는 대표 기사의 판정을 복사해 가짐 (`db.copy_duplicate_judgments`). 인덱싱 · 검색 · 현황은 대표 기사만
- 애플 · 당근 라벨링 (`dd98f6f`) → **9개 검색어 실험 A 지표 갱신** (`3930ce7`, `evaluation/filtering/results/20261113_expA_filtering_6methods`)

| 방법 | Precision | Recall | F1 | LLM 호출 |
| --- | ---: | ---: | ---: | ---: |
| baseline (API 결과 그대로) | 0.412 | 1.000 | 0.584 | 0 |
| 1-a 별칭 포함 여부 | 0.439 | 0.963 | 0.604 | 0 |
| 1-b 검증 키워드 (349건만) | 0.786 | 0.527 | 0.631 | 0 |
| 1-c 규칙 점수만 | 0.482 | 0.774 | 0.594 | 0 |
| 2-b LLM 판정만 | 0.578 | 0.953 | 0.720 | 126 |
| **제안 (규칙 → LLM)** | **0.585** | 0.929 | 0.718 | **115** |

## 2026-11-12: 라벨링 파일 분리

- 라벨 JSON을 `evaluation/filtering/labeled_set_1.json`, `labeled_set_2.json` …으로 검색어 단위로 나눠 저장 (파일당 약 3.5MB, 한 검색어는 한 파일에만, `evaluation/filtering/labeled_store.py`) (`5849327`)

## 2026-11-11: 라벨링 시작, OCR 연결, 크롤링 · 검색 개선

- **라벨링**: 서울여대 · 베라 · 삼전 JSON 업로드, 이 기준 실험 A 지표 (`33dd314`, `2ad8900`). 중복 제거에 제목 고유명사 TF-IDF(`noun`) 추가
- **OCR 연결** (`1a87857`): PR #17에 `ocr.py`만 들어가 웹 준비 단계가 오류로 끝나던 문제
  - `IMAGE_TEXT` 설정: `ocr`(기본, EasyOCR · 비용 0) / `vlm`(LLM 설명) / `off` (예전 `DESCRIBE_IMAGES`도 읽음)
  - 준비는 본문만 인덱싱하고, 준비 완료 뒤 이미지 속 글자 읽기
- **크롤링 실패 줄이기** (`8c660ac`): SSL 실패 시에만 느슨한 설정으로 재시도, 본문 선택자 추가(프라임경제, bnt뉴스), 기사 페이지 타임아웃 5초, 동시 다운로드 24 → **64** (사이트당 8). 측정(257건) 실패 13 → 4건
- **LLM · 임베딩 제한 시간 15초** (`dd33227`): 예전엔 제한이 없어(10분 × 3번) 준비가 수십 분 멈춤. `LLM_TIMEOUT_SECONDS`, `EMBED_TIMEOUT_SECONDS`, 재시도 2번
- **네이버 검색 순서** (`55d058e`, `7a19e1a`): 관련도순 상위 100건(기간 안)을 후보로 삼고 그 안에서 최신 기사부터, 모자라면 최신순으로 채움. 측정(카카오 30일 100건): 하루 안 기사 50 → 69건, 제목에 검색어가 든 기사 44 → 76건

## 2026-11-10: 의미 후보 프롬프트 보강, 웹 초안

- **의미 후보 프롬프트** (`8d61396`): 방송인 강남에 LLM이 지어낸 본명("전형수")이 별칭 · 정의로 들어가던 문제. 정의에 본명 · 나이 금지, 별칭에 본명 · 뜻이 여러 개인 일반 단어("사과") · 1~2글자 약자 금지
- **웹 페이지 초안** (`7e778f2`)
- 속도 측정 (`evaluation/benchmark.py`): 예전 Supabase는 새 연결 약 1.4~1.6초, 쿼리 약 80ms → `qupict/utils/concurrency.py`의 동시 요청 상한 근거

## 2026-11-09: 실행 파일 분리, JSON 라벨링, 의미 기반 검색

- **실행 파일 분리** (`c594793`): `run.py`(서비스) / `admin.py`(DB 관리: collect · collect-all · filter-all · index-all · status · init-db) / `evaluate.py`(평가: label · make-qa · exp-a · exp-b · sim). 예전 명령을 치면 옮긴 곳을 알려 줌
- **JSON 라벨링** (`056975a`): `evaluation/filtering/build_labeled_set.py`가 검색어를 계속 받아 라벨링 (검색어 → 기간 → 의미 → 수집 → 중복 제거 → 최신 대표 기사부터 1 관련 / 2 무관, 검색어 × 의미당 150건). 라벨은 DB에 쓰지 않음. 예전 "검증 키워드" 자리는 **고른 의미 이름**(예: `방송인 강남`)이 대신함
- **실험 A를 정답 JSON으로** (`evaluation/filtering/exp_a_filtering.py`): 라벨링 때 저장한 기준으로 규칙 · LLM 판정을 다시 계산, LLM 판정은 `evaluation/filtering/results/llm_cache.json`에 캐시. 정답 '보류'는 빼고 시스템 '보류'는 관련으로 셈
- **검색어 단독 검색 제거**: "검색어 + 연관어"(최대 8개)와 별칭만. 이유: "강남" 단독 결과가 상한을 채워 방송인 강남 기사가 잘 안 들어옴 (300건 중 100건 → 0건)
- **`targets.yaml` 삭제**: 사람이 적은 값으로 LLM 후보를 덮어쓰던 기능 제거, 모든 곳이 LLM 후보(DB 캐시)만 사용. 1-b 검증어는 `VALIDATION_TERMS`로 옮김
- **고친 버그**
  - LLM 형식 응답 전부 실패: 당시 채팅 모델(`claude-fable-5-1`)이 게이트웨이에서 `tool_choice`를 지원하지 않아 400 → `llm.get_structured_model()`(`json_schema`)로 통일
  - 임베딩 토큰 한도 초과(351,651 > 300,000) → 한 요청 100건씩 (`EMBED_BATCH_SIZE`)
  - Windows `WinError 10054` 로그 → `setup_console()`에서 Selector 이벤트 루프

## 2026-11-08: 파이프라인 전 단계 구현 (DB 버전)

- **수집 ↔ DB** (`f72dbb9`, `6af80ac`): `collect_to_db`는 topic 저장 → 네이버 검색 → DB에 있는 기사는 연결만 → 새 기사만 크롤링 · 저장. 네이버 뉴스 링크는 크롤링에만 쓰고 저장 안 함
- **의미 후보 DB 캐시** (`15580e5`): 같은 검색어는 처음 만든 후보만 씀 (temperature=0이어도 연관어가 실행마다 달라 배제어가 바뀌면 실험 재현이 안 됨). 확인: "애플" 3번 중 LLM 1번
- **필터링** (`92e2ee7`): 중복 제거 → 1차 규칙(연관어 − 배제어, 제목 2점 · 본문 1점, 검색어 없음 또는 ≤ −2면 무관) → 2차 LLM(관련 / 무관 / 보류 + 근거). 규칙으로 '관련'은 주지 않음
  - 확인(방송인 강남 9건): 관련 6 · 무관 3 ("서울 강남구 삼성로" 지역명 등). LLM이 판정을 먼저 쓰고 근거를 나중에 써서 어긋나던 문제 → **근거 먼저** 쓰게 순서 변경
- **인덱싱 · 검색 · 답변** (`a4a5ee7`): 약 500자 문장 단위 청크(앞 청크 마지막 문장 겹침), 이미지 설명 1장 = 청크 1개, (제목 + 청크) 임베딩, pgvector 검색(유사도 0.5 미만 버림), 청크 기반 답변 + 실제 인용한 기사만 출처로
  - 확인(방송인 강남): 본문 청크 22 + 이미지 청크 9, "괌에서 무슨 일" · "밥값 얼마" 정답, 이미지 질문은 "(기사 1, 이미지)" 인용
  - 이미지는 주소를 LLM에 넘기고, 실패하면 파일을 받아서 보냄 (게이트웨이가 WebP · 일부 JPEG 직접 업로드를 거절)
- **DB 일괄 명령 · 실험 코드 · 오프라인 테스트** (`321122a`, `c463e0c`): ask · collect-all · filter-all · index-all · label · status, 실험 A/B/C, 질문 세트 도구
- **라벨링 흐름** (`da656d3`, `68b66d9`): 라벨링 전에 중복 제거, 라벨 붙은 기사는 대표로 고정. 대상당 최대 300건 수집, 최신 대표 기사 150건 라벨
- `old/` 스크립트를 지웠다가 지금 구조에 맞게 복구 (`2da424c`, `552022f`)

## 2026-11-07: 의미 선택 · 수집 구현, 팀 공용 DB 구축

- 폴더 구조 정리 후 import 수정 (`13864c3` 11-06, `a853cb7`)
- **의미 후보** (`ecad2d5`, `e97a77a`, `cbdd9b5`): LLM이 의미 후보(최대 3개, 정의 · 별칭 · 연관어) 생성 → 선택. 고르지 않은 의미의 연관어 = 배제어
  - LLM 출력 정리: 연관어 없는 후보 버림, 한자 섞인 단어 제거, 검색어에 포함된 단어 제거("서울여대" → "여대"), 두 의미에 같은 단어는 양쪽에서 제거, 연관어 2개 이상 겹치는 후보는 같은 의미로 보고 배제어에서 뺌
  - 확인: 눈(날씨 / 신체) · 후드(의류 / 주방) · 마스크(보건용 / 마스크팩)에서 의미를 바꾸면 연관어와 배제어가 정확히 뒤바뀜
- **LLM 연결** (`a6e1cb7`): 모든 LLM 클라이언트를 `llm.py` 한 곳에서, `OPENAI_BASE_URL`로 학교 팩트챗 Gateway 연결. 팀이 키 하나를 같이 씀
  - 크레딧 측정(1회): `claude-haiku-5-5` 약 0.31, `gpt-5.6-luna` 약 0.36, `gemini-3.7-flash` 약 1.44, 임베딩 약 0
- **수집** (`55ad0d4`): "검색어 + 연관어" · 별칭 동시 검색, 본문(네이버 → 언론사 원문) · 언론사 · 이미지(기사당 최대 5장, 아이콘 · 로고 제외) · 캡션
  - EUC-KR 페이지가 깨져 저장되던 문제 → 문자셋 판별
  - 이미지 파일은 DB에 저장하지 않음 (팀 결정). 주소 · 캡션 · 설명만
  - 확인(30건씩): 방송인 강남 본문 27 / 신체 눈 30
- **팀 공용 DB** (`1d28ca3`, `dcd106e`, `c4291f1`): PostgreSQL + pgvector (로컬 Docker → Supabase). 기사는 link 기준 한 번만 저장, 기간은 발행일로 조회 시 결정, 판정(`status`)과 정답(`label`) 분리
  - **DB 담당에게 넘긴 0단계 저장 값** (예전 `docs/STRUCTURE.md`, 12-10에 옮김. PostgreSQL 시절 제안이라 `TEXT[]` · `JSONB` 표기. 지금은 Firestore)
    - `qupict/prepare/sense.py`가 돌려주는 값은 `qupict/core/schemas.py`의 아래 형태. `.model_dump()`로 dict가 됨

| 형태 | 필드 | 저장 위치 (제안) |
| --- | --- | --- |
| `SenseCandidates` | `query`, `senses`(최대 3개, 순서 = 자주 쓰이는 순), `model` | `query_senses`: 검색어 + 순번 + 아래 `Sense` 필드 + 생성 모델·일시 |
| `Sense` | `name`, `definition`, `aliases[]`, `related_terms[]`, `is_custom` | 배열은 `TEXT[]` 또는 `JSONB` |
| `SelectedSense` | `query`, `sense`, `excluded_terms[]`, `other_senses[]` | `topics`: 선택한 sense 참조 + `excluded_terms` + 기간 |

  - 같은 검색어는 `query_senses`에 이미 있으면 LLM을 다시 부르지 않고 그 후보를 씀 (캐싱 = 후보 일관성)
  - 직접 입력한 의미(`is_custom = true`)는 LLM 후보가 아니므로 `topics`에 sense 내용을 직접 저장하거나, `query_senses`에 별도 행으로 넣고 표시하도록 요청
  - `excluded_terms`는 2단계 규칙 필터의 배제어, `other_senses`는 3단계 LLM 검증의 대조 기준
- 의존성: `httpx==0.27.2` 고정 (openai 1.55.0과 0.28의 `proxies` 오류)

## 2026-11-04 ~ 06: 팀 개발 시작

- 팀 개발용 `.gitignore` (`ca9937e`)
- 기존 코드를 `qupict/`(파이프라인)와 `old/`(예전 평가 스크립트)로 옮김 (`13864c3`, 이름만 변경)
- 기존 파일 → 새 파일 (예전 `docs/STRUCTURE.md`에 있던 표, 12-10에 옮김. 새 파일 경로는 12-07 역할별 폴더 기준)

| 새 파일 | 기존 파일 |
| --- | --- |
| `run.py` | `main.py` |
| `qupict/core/config.py` | `config.py` |
| `qupict/core/schemas.py` | `app/schemas.py` |
| `qupict/core/llm.py` | `app/embeddings.py` |
| `qupict/prepare/sense.py` | `app/query_understanding.py` |
| `qupict/prepare/collect.py` | `app/news_search.py` + `app/crawler.py` |
| `qupict/prepare/filtering.py` | `app/deduplication.py` + `app/relevance_filter.py` |
| `qupict/answer/retrieval.py` | `app/vector_store.py` (FAISS는 실험 B 비교용으로 유지, 서비스는 DB 벡터 검색) |
| `qupict/answer/qa.py` | `app/rag_chain.py` |
| `qupict/core/db.py`, `qupict/prepare/indexing.py` | 새로 작성 |

## 2026-07-18 ~ 31: 프로토타입 (ssshyun1001_개인프로젝트)

- 뉴스 QA 첫 버전: 네이버 뉴스 수집 → 필터 → FAISS 검색 → 답변
- 크롤링 개선, 제외어 필터, HyDE 검색 평가(표본 20개), 데이터셋 추가 검증
- 이후 11월 팀 개발에서 `old/`로 옮겨 구조를 다시 짬
