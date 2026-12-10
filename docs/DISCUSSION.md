# 팀 상의 목록 (2026-12-07)

코드 전체를 검토하면서 나온 것 중 **혼자 정하기 어려운 것**만 모았습니다.
항목마다 "상황 → 선택지 → 정할 것" 순서이고, 결정이 나면 `결정` 칸을 채워 주세요.

- **A. 서비스 · 코드**: OCR 방식 등 서비스 동작에 대한 결정
- **B. 코드 정리**: 정리 목록 중 아직 남은 결정
- **C. 공유만**: 상의 없이 고쳐도 되는 버그 (누가 고칠지만 정하면 됨)
- **D. 12-07 구조 변경 안내**: 폴더 · 파일 이름이 바뀐 것 (작업 중인 브랜치가 있으면 꼭 확인)

### 12-10 회의 결과 (A. 서비스 · 코드)

| 항목 | 결정 |
| --- | --- |
| A-1. 배포 사이트 OCR | **① Google Cloud Vision API**를 붙여서 OCR이 되게 시도 |
| A-2. 유사도 0.5 기준 | **1. 지금 동작 유지** (0.5는 벡터 검색에만 적용) |
| A-3. 공개 사이트 요청 제한 | **제한 두지 않음.** 사이트는 **12월까지만 열고 닫음** (유지비를 감당할 수 없음) |
| A-4. 답변에 일반 지식 섞기 | **1. 수정 없음** (지금대로) |
| A-5. CI (배포 전 자동 확인) | **하지 않음** (필요 없음) |

---

## A. 서비스 · 코드

### A-1. 배포 사이트에서 OCR을 어떻게 살릴까 (가장 중요)

**상황**

- 배포 사이트(Cloud Run)는 `IMAGE_TEXT=off`라서 **새 기사의 사진은 OCR하지 않습니다.**
  - 이미 DB에 저장된 OCR · VLM 결과는 답변에 씁니다. 이미지 글은 기사 문서에 저장되어 topic끼리 같이 씁니다.
  - 그래서 팀원이 로컬에서 OCR을 켜고 준비한 검색어만 사진 속 글자가 반영되고, 사용자가 사이트에서 처음 찾는 검색어는 반영되지 않습니다.
  - `admin.py index-all`에는 OCR 옵션이 없습니다(VLM 설명 또는 `--no-images`만 있음).
- README는 "사진 속 글자(OCR)까지 답변에 반영"을 핵심 기능으로 소개합니다. → **README 내용과 실제 사이트가 다릅니다.**
- 꺼 둔 이유는 메모리와 속도입니다. 12-07 로컬 PC(Windows, CPU만)에서 잰 값:

| 항목 | 측정값 |
| --- | ---: |
| Kiwi만 올렸을 때 메모리 | 약 520MB |
| + torch · EasyOCR 모델 | 약 1,020MB |
| 이미지 1장 읽는 순간 최고 메모리 | **약 1,750MB** |
| 1장 읽는 시간, CPU 스레드 1개 (Cloud Run CPU 1개와 비슷) | **26~28초** |
| 1장 읽는 시간, CPU 스레드 12개 | 7~9초 |

- 측정용 이미지: 1200×800, 글자 10줄. 시간의 대부분은 "글자 위치 찾기(detect)" 단계입니다
  (스레드 1개 기준 detect 5~15초, 글자 읽기 1~2초). `qupict/prepare/ocr.py` 주석의 "CPU면 1~3초"보다 훨씬 느립니다.
- 배포 서버는 메모리 2GiB · CPU 1개 · 최대 1대입니다. 웹 서버 · 대화 · 검색 인덱스까지 합치면 2GiB를 넘을 가능성이 큽니다.
  메모리를 넘으면 서버가 다시 켜지고, 접속 중인 사용자의 작업과 대화가 모두 사라집니다.
- OCR은 관련 기사당 최대 2장입니다. 관련 기사가 100건이면 최대 200장이라 CPU 1개로는 수십 분이 걸립니다.
- 지금 코드는 **처음 찾는 검색어면 OCR이 끝나야 질문을 받습니다**(`web.py` `_run_job`). OCR을 그냥 켜면 그동안 사용자가 질문을 못 합니다.

**선택지**

| | 방법 | 좋은 점 | 아쉬운 점 |
| --- | --- | --- | --- |
| ① | **Google Cloud Vision API**로 OCR (로컬은 EasyOCR도 고를 수 있게 남김) | 서버 메모리 · CPU를 거의 안 씀. 여러 장을 동시에 보내 장당 1초 안팎. 한국어 인식이 좋은 편. 이미 쓰는 GCP 프로젝트와 서비스 계정을 그대로 씀 | 월 1,000장 무료, 그 뒤 1,000장당 약 $1.5 (가격 페이지 확인 필요). GCP 콘솔에서 Vision API를 켜야 함. README의 "EasyOCR · 비용 0" 설명 수정 |
| ② | EasyOCR 그대로 + **Cloud Run 사양 올리기** (4GiB, CPU 2~4개) | 지금 코드와 설명 유지 | 서버 비용 증가. 그래도 검색어 하나에 수 분. 모델을 배포 이미지에 미리 넣기, OCR 중에도 질문 받기, 장수 상한 같은 코드 수정 필요 |
| ③ | 서버는 계속 끄고 **팀원 PC에서 미리 OCR** (`admin.py`에 OCR 명령 추가) | 비용 · 배포 변경 없음. 시연용 검색어는 확실히 OCR됨 | 사이트에서 새로 찾는 검색어는 계속 OCR 없음. README 문구를 이에 맞게 고쳐야 함 |

**추천**: 사이트에서 모든 검색어에 OCR이 되게 하려면 ①, 발표 · 시연만 대비하려면 ③.
어느 쪽이든 **OCR 때문에 첫 질문이 막히지 않게** 바꾸는 것은 같이 하는 것이 좋습니다.

**정할 것**

- [x] ① / ② / ③ 중 무엇으로 할지
- [ ] ①이면: Vision API를 누가 켤지, 월 비용 상한을 둘지
- [x] ③이면: 미리 OCR할 검색어 목록, README 문구를 어떻게 고칠지 (③이 아니어서 해당 없음)
- [ ] 배포 이미지에서 torch · easyocr를 뺄지 (①·③이면 서버에서 안 쓰는데 이미지 크기와 빌드 시간만 늘림. 로컬용으로는 따로 설치)

결정: ① (12-10 회의). GCP Vision API를 붙여서 배포 사이트에서도 OCR이 되게 시도한다.
Vision API를 누가 켤지 · 월 비용 상한 · torch · easyocr를 뺄지는 아직 정하지 않음

---

### A-2. Hybrid 검색에서 유사도 0.5 기준을 어떻게 볼까

**상황**

- 팀에서 "확실히 관련된 근거만 쓰도록" 유사도 기준을 0.5로 정했습니다(`qupict/core/config.py`).
- Hybrid 검색은 벡터 결과만 0.5로 거르고, **BM25(키워드) 결과는 단어 하나만 겹쳐도 그대로 합칩니다**(`qupict/answer/retrieval.py` `search_topic`).
  그래서 0.5 미만인 청크도 답변 근거로 들어갈 수 있습니다.
- `web.py` 주석에도 "하이브리드 검색은 검색어 단어만 겹쳐도 청크를 찾아와서 '검색 0개'가 거의 안 걸린다"고 적혀 있습니다.
- 실험 B의 Recall@5 0.621은 이 동작 그대로 잰 값입니다. 기준을 BM25에도 걸면 수치가 바뀔 수 있어 실험을 다시 해야 합니다.

**선택지**

1. 지금 동작이 의도한 것 → 문서(README · `qupict/core/config.py` 주석)만 "0.5는 벡터 검색에만 적용"으로 고침
2. BM25에도 최소 기준(최소 점수 또는 겹치는 단어 수)을 두고 실험 B를 다시 돌림

**정할 것**

- [x] 1 / 2

결정: 1 (12-10 회의). 지금 동작을 그대로 유지한다 (0.5 기준은 벡터 검색에만 적용, 실험 B 다시 하지 않음)

---

### A-3. 공개 사이트 요청 제한

**상황**

- 누구나 `/api/prepare`를 기사 수 최대 500건으로 반복해서 보낼 수 있고, 요청마다 LLM · 임베딩 비용이 나갑니다.
- 서버가 최대 1대라 한 사람이 몰아서 요청하면 다른 사용자도 모두 느려집니다.

**정할 것**

- [x] 제한을 둘지
- [x] 둔다면 값: 예) IP당 동시 준비 1~2개, 서버 전체 동시 준비 N개, 기사 수 최대값(지금 500)을 낮출지 (제한을 두지 않아 해당 없음)

결정: 제한 두지 않음 (12-10 회의). 사이트는 **12월까지만 열어 두고 닫는다.** 유지비를 계속 감당할 수 없기 때문

---

### A-4. 답변에 일반 지식을 섞어도 될까

**상황**

- 답변 프롬프트 3번 규칙은 "[참고 기사]에 없는 내용은 일반 지식으로 보충해도 된다"입니다(`qupict/answer/qa.py`). 출처 표시만 금지합니다.
- README는 서비스를 "근거 기반 질의응답 · 찾고 싶은 뉴스만 근거로"라고 소개합니다.
- 발표에서 "기사에 없는 내용은 왜 답했냐"는 질문이 나올 수 있습니다.

**선택지**

1. 지금대로 두고 발표 · README에서 "기사가 1순위, 없으면 일반 지식 + 못 찾았다고 밝힘"으로 설명
2. 기사에 없으면 일반 지식 없이 "찾지 못했다"로만 답하게 바꿈

**정할 것**

- [x] 1 / 2

결정: 1 (12-10 회의). 수정 사항 없음, 지금대로 둔다

---

### A-5. 배포 전에 테스트 자동 실행 (CI)

**상황**

- `main`에 merge하면 확인 없이 바로 배포됩니다(`.github/workflows` 없음).
- 오프라인 테스트(`tests/`)는 12-08에 폴더째 삭제했습니다(`b50dc75`). 그래서 지금은 자동으로 돌릴 테스트가 없습니다.
  - 지우기 전에는 API · DB 없이 도는 18묶음이 있었고, 필요하면 git 기록에서 되살릴 수 있습니다.
- 테스트 없이도 PR마다 할 수 있는 가벼운 확인: 모든 모듈 import, `run.py` · `admin.py` · `evaluate.py` `--help` 실행 (API 키 · DB 필요 없음).

**정할 것**

- [x] 테스트를 다시 둘지 (예전 `tests/`를 되살릴지, 꼭 필요한 것만 새로 만들지, 두지 않을지)
- [x] GitHub Actions로 PR마다 위 확인(테스트를 두면 테스트까지)을 돌릴지
- [x] 확인이 실패하면 merge를 막을지 (branch protection)

결정: 하지 않음 (12-10 회의). 필요 없다고 봄: 테스트를 다시 두지 않고, GitHub Actions · branch protection도 쓰지 않음

---

## B. 코드 정리

코드 정리 목록(예전 `docs/CLEANUP.md`, 12-10부터 [PROGRESS.md](PROGRESS.md) 2026-11-27 항목)에서 **상의가 필요한 것으로 남은 항목**과, 이번 확인에서 새로 나온 정리 결정입니다.

### B-1. `docs/CLEANUP.md` 지우기

**상황**

- 12-07에 파일 하나하나 확인한 결과, 상의 항목을 빼면 CLEANUP.md의 할 일은 **모두 끝났습니다.**
  - 1번 지울 파일 5종, 2번 `benchmark.py` 수정, 3번 코드 정리 8개, 4번 `.dockerignore`의 `venv/` 모두 반영됨
  - 체크리스트 마지막 줄 "README · PROGRESS의 테스트 수 · 폴더 구조 갱신"도 실제로는 끝나 있어서 12-07에 체크함
    (PROGRESS는 18묶음, README는 테스트 수를 적지 않고 폴더 구조에도 `old/` · `tools/` 없음)
- 남은 상의 항목(`20261112_expA_llm_verdict_reasons.csv`)은 아래 B-3으로 옮겼습니다. → CLEANUP.md에만 있는 할 일은 없습니다.
- `docs/PROGRESS.md`의 "남은 일 > 불필요한 코드 정리"와 "2026-12-06: 코드 정리" 제목, README의 `docs/` 설명이 `docs/CLEANUP.md`를 가리킵니다.
  지우면 이 부분은 커밋 번호로 바꾸거나 "(CLEANUP.md, 삭제됨)"으로 고쳐야 합니다.
- 지워도 git 기록에는 남아서 필요하면 언제든 볼 수 있습니다.

**선택지**

1. 지운다 (PROGRESS · README에서 가리키는 곳만 고침)
2. 정리 기록으로 남겨 둔다 (마지막 체크리스트만 체크)

**정할 것**

- [x] 1 / 2

결정: 1 (12-10). 내용은 PROGRESS.md 2026-11-27 항목의 "코드 정리 목록"으로 옮기고 CLEANUP.md는 삭제. PROGRESS · README에서 가리키던 곳도 고침

### B-2. `docs/STRUCTURE.md` 지우기 · 고치기 (12-10부터 `docs/DBstructure.md`)

**상황**

- 내용이 오래됐습니다.
  - 12-07에 폴더 구조의 `qupict/` · `evaluation/` 부분과 지운 `qa_set.yaml` 표기만 고침.
    12-10에 지난 경과("실험 전까지" 제목, 기존 파일 → 새 파일 표, PostgreSQL 시절 "DB 담당에게")는 PROGRESS.md로 옮김
  - 실행 파일 중 `web.py` · `admin.py` · `evaluate.py` 설명이 빠져 있습니다.
  - "실행" 부분의 `python run.py senses / collect / filter / index`는 지금 `run.py`에 없는 명령입니다.
- 대부분은 README와 겹칩니다(폴더 구조, DB 컬렉션 표).
- **STRUCTURE.md에만 있는 내용**은 "정해 둔 규칙" 목록입니다: 기사는 link 기준 한 번만 저장, 중복은 `duplicate_of` 하나로 표시,
  판정(`status`)과 정답 라벨(`label`)은 따로, 임베딩 차원을 바꾸면 `db.EMBEDDING_DIM`과 벡터 인덱스도 바꿔야 함 등.
  README에는 이 중 일부만 짧게 있습니다.
- README의 폴더 구조(`docs/` 설명)와 PROGRESS 맨 위 안내 문장이 STRUCTURE.md를 가리킵니다.

**선택지**

1. 지운다: "정해 둔 규칙"은 README의 DB 설계 부분에 옮기고, README · PROGRESS의 링크를 고침
2. 줄인다: 폴더 구조처럼 README와 겹치는 부분은 빼고 "DB 규칙" 문서로만 남김 (지금 Firestore 기준으로 고침)
3. 지금 구조에 맞게 전부 고친다 (README와 겹치는 내용을 두 곳에서 관리해야 함)

**추천**: 1 또는 2. 같은 내용을 두 곳에 두면 이번처럼 한쪽만 오래된 채로 남기 쉽습니다.

**정할 것**

- [x] 1 / 2 / 3

결정: 2 (12-10). `docs/DBstructure.md`로 이름을 바꾸고 `qupict/core/db.py` 기준 DB 구조(컬렉션 · 필드 · 인덱스 · 규칙)만 남김. 폴더 구조 · 실행은 README에 맡김

### B-3. 그 밖의 정리

| 항목 | 출처 | 상황 | 정할 것 | 결정 |
| --- | --- | --- | --- | --- |
| `evaluation/filtering/results/20261112_expA_llm_verdict_reasons.csv` | 코드 정리 목록 2번 (PROGRESS 11-27) | 어디서도 읽거나 언급하지 않는 실험 A 판정 근거 표(279행). 만든 스크립트도 없음. 12-06에 "팀원과 이야기한 뒤 삭제"로 정함 | 지울지, 실험 A 판정 근거 자료로 남길지 (남기면 README나 PROGRESS에 무엇인지 한 줄 설명) | |
| 배포 이미지의 torch · easyocr | 새로 발견 | 서버에서 OCR을 끈 상태인데 `Dockerfile`과 `requirements.txt`로 계속 설치함 | A-1 결정에 따름 | 아직 (A-1은 12-10 회의에서 ①로 정해짐. 뺄지는 Vision API를 붙일 때 같이 정함) |

---

## C. 공유만 (상의 없이 고쳐도 되는 버그)

| 위치 | 문제 | 고치는 방법 | 담당 |
| --- | --- | --- | --- |
| `qupict/prepare/filtering.py` `llm_verify` | **(12-10 고침)** 고치기 전에는 LLM이 답하지 않은 기사를 `while True`로 **끝없이** 다시 물었다. API 키 만료 · 게이트웨이 장애 · 모델이 계속 거부하는 기사가 있으면 준비가 영원히 멈추고, 같은 검색어를 준비하려는 다른 사용자도 같이 멈췄다 (`_topic_lock`) | 처음 제안: 최대 회차(예: 5회), 넘으면 '보류' → **적용**: 다시 묻기 최대 25회(`LLM_MAX_RETRIES`), 넘으면 '무관'으로 판정 (근거 "LLM 응답 없음 (다시 묻기 25회 초과): 무관으로 처리", 실험 A `llm_cache.json`에는 저장하지 않음). 브랜치 `fix/llm-verify-retry-limit` | 고침 |
| `qupict/answer/qa.py` `_CITE_RE` | 괄호 없는 "관련 **기사 3**건"도 기사 3 인용으로 센다. 이 값으로 출처 목록과 "DB 기사로 먼저 답할지"(`NotInDbYet`)를 정함 | 화면(`app.js` `citeHtml`)처럼 `(기사 N)` 괄호 형태만 찾기 | |
| `web.py`, `qupict/answer/bm25.py` | 서버 메모리의 캐시가 지워지지 않고 계속 늘어남: `_candidates` · `_topic_locks` · `_query_locks` · `_recent_prepared` · BM25 `_cache`(topic마다 청크 본문 전체). 2GiB 서버에서 오래 켜 두면 메모리 부족 가능 | 크기 상한(LRU) 또는 오래된 것 지우기 | |
| `web.py` → `run.py` | 웹 서버가 터미널 실행 파일(`run.py`)에서 `prepare_topic` 등을 가져다 씀 | 공용 함수를 `qupict/pipeline.py`로 옮기기 (동작은 그대로) | |

---

## D. 12-07 구조 변경 안내 (상의 아님, 꼭 확인)

자세한 내용은 [PROGRESS.md](PROGRESS.md)의 2026-12-07 항목에 있습니다.

| 바뀐 것 | 예전 | 지금 |
| --- | --- | --- |
| 서비스 코드 폴더 | `qupict/*.py` 17개가 한 폴더 | `qupict/core/` (config · schemas · llm · db) · `qupict/prepare/` (sense · collect · filtering · indexing · ocr · hot) · `qupict/answer/` (retrieval · bm25 · qa) · `qupict/utils/` (concurrency · timing · cli) · `qupict/pipeline.py` |
| 실험 폴더 | `evalset/` · `experiments/` | `evaluation/filtering/` (실험 A · 중복 확인) · `evaluation/retrieval/` (실험 B · 유사도 확인) · `evaluation/common.py` · `evaluation/benchmark.py` |
| 결과 폴더 | `experiments/results` · `results_hyde_hybrid` · `results_image` | `evaluation/retrieval/results/` 하나 (중복 확인 md는 `evaluation/filtering/results/`) |
| 결과 파일 이름 | `exp_b_retrieval_20261116_1624` 등 | `날짜_실험_무엇을_기법` (예: `20261116_expB_retrieval_base_hyde_reranker`) |

- **import가 바뀌었습니다.** 예: `from qupict.db import …` → `from qupict.core.db import …`, `from evalset.exp_a_filtering …` → `from evaluation.filtering.exp_a_filtering …`
- 작업 중인 브랜치에서 `qupict/`나 실험 파일을 고치고 있다면, 이 변경을 받은 뒤 merge 충돌과 import를 확인해 주세요.
- 실행 명령도 바뀌었습니다. 예: `python experiments/check_dedup.py` → `python evaluation/filtering/check_dedup.py`. `python evaluate.py …` · `python web.py` · `python run.py …` · `python admin.py …`는 그대로입니다.
- 파일 내용(로직)은 바꾸지 않았고, 오프라인 테스트 18묶음 통과와 `web.py` 실행을 확인했습니다.
