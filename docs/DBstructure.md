# QuPicT DB 구조 (Google Cloud Firestore)

2026-12-10 기준, `qupict/core/db.py`의 저장 형태를 실제 DB(GCP 콘솔 Firestore Studio)와 대조해 정리했습니다.
컬렉션 7개의 문서를 하나씩 열어 필드 이름 · 형식이 아래 표와 같은지, 인덱스 3개가 있는지 확인했습니다. DB를 읽고 쓰는 코드는 모두 `db.py` 한 곳에 있습니다.
폴더 구조 · 실행 방법은 [README](../README.md), 지난 경과(PostgreSQL · Supabase 시절 포함)는 [PROGRESS.md](PROGRESS.md)에 있습니다.

## 연결

| 항목 | 값 |
| --- | --- |
| DB | Firestore 네이티브 모드 · 표준 버전, `(default)` 데이터베이스 (무료 한도는 `(default)`에만 있음) |
| GCP 프로젝트 · 리전 | `qupict`, 서울 `asia-northeast3` (2026-11-16 생성) |
| 백업 | 예약된 백업 **사용 안 함**. 암호화는 Google 관리 키 |
| 환경변수 | `FIRESTORE_PROJECT=qupict` (없으면 DB 없이 메모리 모드), `FIRESTORE_DATABASE` (기본 `(default)`) |
| 인증 | 로컬: `gcloud auth application-default login` (본인 Google 계정), Cloud Run: 붙어 있는 서비스 계정 (`Cloud Datastore 사용자` 역할) |
| 인덱스 만들기 | `python admin.py init-db` (권한: `Cloud Datastore 색인 관리자`) |

## 컬렉션 한눈에

```text
query_senses/{hash(검색어, 의미 이름)}       ① 검색어별 의미 후보
topics/{topic id}                          수집 대상 = 검색어 + 고른 의미   ← counters/topics 에서 번호 발급
topic_keys/{hash(검색어, 의미 이름)}         (검색어, 의미 이름) → topic id   (같은 topic이 두 번 생기지 않게)
counters/topics                            다음 topic id
articles/{hash(link)}                      ② 기사 (+ 이미지는 문서 안 맵)    여러 topic이 같이 씀
article_topics/{topic id}_{hash(link)}     ③ topic별 판정 · 중복 표시 · 정답 라벨
chunks/{hash(link)}_{번호 3자리}             ④ 청크 + 임베딩, ⑥ 벡터 검색 대상
```

- 문서 id의 `hash`는 SHA-1 앞 24글자입니다. 코드 밖(파이프라인)에서는 기사를 **link**로 가리키고, 해시 키는 `db.py` 안에서만 씁니다.
- 시각은 모두 UTC로 저장합니다 (화면에 보일 때 한국 시간으로 바꿈).

```text
query_senses ──sense_id──> topics <──topic_id── article_topics ──article_key──> articles <──article_key── chunks
                                                                   (duplicate_of → 대표 기사 article_key)
```

## 컬렉션별 필드

### `query_senses`: 의미 후보

| 필드 | 내용 |
| --- | --- |
| `query` | 검색어 |
| `name` · `definition` · `aliases[]` · `related_terms[]` | 의미 이름 · 정의 · 별칭 · 연관어 |
| `rank` | LLM 후보 순위 (1~3). 직접 입력한 의미는 `null` |
| `is_custom` | "기타"로 직접 입력한 의미면 `true` |
| `includes[]` | 직접 입력한 의미에 포함되는 LLM 후보 이름 (이 후보들은 '다른 의미'로 보지 않음) |
| `use_count` · `last_used_at` | 사용자가 고른 횟수 · 마지막으로 고른 시각 (후보 순서: 많이 고른 순) |
| `model` · `created_at` | 후보를 만든 LLM (직접 입력은 `""`) · 만든 시각 |

### `topics`: 수집 대상

| 필드 | 내용 |
| --- | --- |
| `id` | 정수 topic id (문서 id와 같음) |
| `query` · `sense_name` | 검색어 · 고른 의미 이름 |
| `sense_id` | `query_senses` 문서 id (저장된 후보가 없으면 `null`) |
| `definition` · `aliases[]` · `related_terms[]` · `is_custom` | 고른 의미 내용 (복사해 둠) |
| `excluded_terms[]` | 배제어 (고르지 않은 LLM 의미의 연관어). ③ 규칙 필터에 씀 |
| `other_senses[]` | 고르지 않은 의미 목록 (`name` · `definition` · `aliases` · `related_terms` · `is_custom`). ③ LLM 판정의 대조 기준 |
| `last_collected_at` | 마지막 수집 시각 (DB 기사로 먼저 답할 때 "언제까지 모은 기사인지" 표시) |
| `created_at` · `updated_at` | 만든 시각 · 마지막으로 다시 저장한 시각 |

`topic_keys` 문서는 `id` · `query` · `sense_name`, `counters/topics` 문서는 `next`(다음 번호) 하나입니다. 둘 다 `save_topic`의 트랜잭션 안에서만 씁니다.

- `topic_keys`와 `query_senses`는 같은 해시(검색어, 의미 이름)를 문서 id로 씁니다. 그래서 LLM 후보로 만든 topic이면 두 컬렉션에 같은 id의 문서가 있습니다.
- 예 (12-10): `topic_keys/05ea…` = `{id: 68, query: "눈", sense_name: "자연현상 눈"}`, `counters/topics` = `{next: 73}` (지금까지 topic id 1~72를 발급)

### `articles`: 기사

| 필드 | 내용 |
| --- | --- |
| `link` | 언론사 원문 주소 (네이버 뉴스 링크는 크롤링에만 쓰고 저장하지 않음) |
| `title` · `description` · `content` | 제목 · 네이버 검색 요약 · 본문 |
| `press` · `pub_date` | 언론사 · 발행일 (없으면 `null`) |
| `collected_at` | 수집 시각 |
| `embedding` · `embedding_model` | 제목 + 본문 임베딩 (1536차원 Vector). 다음 실행 때 다시 계산하지 않도록 저장 |
| `images` | 이미지 맵 `{이미지 키: {...}}` (아래 표). 이미지 파일 자체는 저장하지 않음 |
| `image_bases[]` | 이미지 주소에서 `?` 뒤를 뗀 목록. 골든셋 근거가 이미지 주소일 때 기사를 찾는 데 씀 |
| `chunk_count` | 저장된 청크 수 (0이면 아직 청크 없음) |

`images.{이미지 키}` (이미지 키 = 주소 해시 12글자, 이미지 id = `"기사 키/이미지 키"`)

| 필드 | 내용 |
| --- | --- |
| `position` · `url` · `caption` | 기사 안 순서 · 주소 · 캡션 |
| `llm_description` | 이미지 속 글. VLM 설명 또는 OCR 글자 (빈 글자도 "처리함"으로 저장) |
| `described_model` · `described_at` | 만든 방법 (`easyocr` · `google-vision`이면 OCR, 그 밖은 VLM 모델 이름) · 시각 |

### `article_topics`: topic별 판정

문서 id = `{topic id}_{기사 키}`. 조인이 없어서 기간 조건 · 현황 계산에 필요한 값(`link` · `pub_date` · `chunked`)을 복사해 둡니다.

| 필드 | 내용 |
| --- | --- |
| `topic_id` · `article_key` · `link` | 어느 topic의 어느 기사인지 |
| `pub_date` | 기사 발행일 (기간 조건용 복사본) |
| `search_term` | 이 기사를 찾은 검색 문장 (검색어 + 연관어 또는 별칭) |
| `duplicate_of` | 중복이면 대표 기사의 `article_key`, 아니면 `null` |
| `status` · `stage` | 시스템 판정 `관련` / `무관` / `보류` · 판정 단계 `rule` / `llm` (아직 판정 전이면 둘 다 `null`) |
| `reason` · `judged_model` · `judged_at` | 판정 근거 한 줄 · LLM 판정 모델 · 판정 시각 |
| `label` · `labeled_at` | 사람이 붙인 정답 라벨 (`관련` / `무관` / `보류`) · 시각. 실험용 |
| `chunked` | 이 기사에 청크가 있는지 (`articles.chunk_count > 0`의 복사본) |
| `created_at` | 연결한 시각 |

- 판정 칸은 처음부터 `null`로 넣어 둡니다 (`== null` 조건으로 "아직 판정 안 한 기사"를 찾기 위해).
- 지금 LLM 판정은 `관련` / `무관`만 냅니다. `보류`는 예전 판정 · 사람 라벨과 맞추려고 값으로 남겨 둔 것입니다.

### `chunks`: 청크 + 임베딩

문서 id = `{기사 키}_{번호 3자리}` (예: `…_000`). 출처 표시와 기간 조건을 위해 기사 값을 복사해 둡니다.

| 필드 | 내용 |
| --- | --- |
| `article_key` · `link` · `title` · `press` · `pub_date` | 기사 정보 (복사본) |
| `chunk_index` | 기사 안 순서 |
| `source` · `image_id` | `body`(본문) / `image`(이미지 글). 이미지면 이미지 id |
| `content` | 청크 글 (본문 약 500자, 이미지 1장 = 청크 1개) |
| `embedding` · `embedding_model` | (제목 + 청크) 임베딩, 1536차원 Vector |
| `search_keys[]` | 검색 대상 표시 `"topic id:판정"` (예: `"9:관련"`). 이 기사가 **대표 기사(중복 아님)로 판정된 topic마다** 하나 |
| `created_at` | 저장 시각 |

- 실제 예 (12-10): IT조선 "애플, 28년 커뮤니티 문 닫는다" 기사는 topic 11(애플 · 기업 Apple)에서는 중복(`duplicate_of` 있음, 판정 `관련` 복사)이고 topic 55에서는 대표 기사입니다.
  그래서 이 기사의 청크 6개는 `search_keys = ["55:관련"]`만 가지고, topic 11 검색에는 대표 기사의 청크가 나옵니다.

## 인덱스 (`init_db`)

한 필드 조건은 Firestore가 자동으로 만드는 인덱스로 되고, 아래 3개만 직접 만듭니다.

| 컬렉션 | 필드 | 쓰는 곳 | 항목 수 · 크기 (12-09) |
| --- | --- | --- | ---: |
| `article_topics` | `topic_id` ↑, `pub_date` ↑ | topic의 기사를 발행일 기간으로 가져오기 | 4,213 · 505KB |
| `chunks` | `search_keys` (배열 포함), `embedding` (벡터, flat, 1536) | 벡터 검색 (기간 없음) | 9,272 · 109.6MB |
| `chunks` | `search_keys` (배열 포함), `pub_date` ↑, `embedding` (벡터, flat, 1536) | 벡터 검색 + 발행일 기간 | 9,272 · 109.7MB |

- 항목 수 · 크기는 콘솔 "색인" 화면 값입니다. 항목 수는 인덱스에 들어간 값의 수라서 문서 수와 정확히 같지는 않습니다 (발행일이 없거나 `search_keys`가 빈 문서는 빠지고, `search_keys` 값이 여러 개면 여러 번 셈).
- 인덱스를 처음 만들면 몇 분 걸리고, 그동안 검색은 "인덱스 필요" 오류가 납니다.

## 검색이 DB를 쓰는 방법

- **벡터 검색** (`search_chunks`): `chunks`에서 `search_keys array_contains_any ["{topic}:관련", ...]` + 발행일 기간으로 거른 뒤 `find_nearest`(코사인, 정확한 KNN). 유사도 = 1 − 거리
- **키워드 검색용 목록** (`search_chunk_rows`): 같은 조건(기간 없음)의 청크 전부를 임베딩 없이 읽어 BM25 인덱스를 만듦. 청크 수가 바뀌었는지는 집계 쿼리 `count_search_chunks`로 확인 (문서를 읽지 않음)
- **질문 가능 기사 수** (`searchable_stats`): `article_topics`에서 판정 · 중복 아님 · `chunked` · 기간으로 셈

## 정해 둔 규칙

- **기사는 link 기준 한 번만 저장**: 여러 topic에 걸린 기사는 `article_topics`로 연결합니다. 본문 · 청크 · 임베딩 · 이미지 글은 한 번만 만들고 topic끼리 같이 씁니다.
- **기간은 topic에 저장하지 않음**: 조회할 때 기준 시각(기본 = 질문한 시각)에서 `[지금 - period_days, 지금]` 안에 **발행된** 기사만 씁니다. 발행일이 없는 기사는 기간 조건이 있으면 빠집니다.
- **같은 topic 재사용**: `(검색어, 의미 이름)`이 같으면 같은 topic입니다. 다시 요청하면 검색은 다시 하지만, DB에 있는 기사는 크롤링하지 않고 연결만 하고 새 기사만 저장합니다 (`link_known_articles` → `save_articles`).
- **중복은 `duplicate_of` 하나로 표시**: 중복 기사는 대표 기사의 판정을 복사해 받고(`copy_duplicate_judgments`), 청크 · 검색 · 현황은 대표 기사만 씁니다.
- **판정이 바뀌면 청크의 `search_keys`도 같이 바꿈**: `save_judgments` · `save_duplicates` · `reset_topic_filter`가 끝에 `_sync_search_keys`를 부릅니다.
- **청크는 기사 단위로 통째로 교체**: `save_chunks_many`가 새 청크를 쓰고, 예전보다 줄었으면 남는 청크 문서를 지우고, `articles.chunk_count`와 모든 topic 연결의 `chunked`를 바꿉니다.
- **판정과 정답 라벨은 따로**: `status`(시스템 판정)와 `label`(사람 정답)은 같은 값을 쓰는 서로 다른 필드입니다. `reset_topic_filter`는 판정 · 중복 표시만 지우고 라벨은 남깁니다.
- **임베딩은 1536차원** (`text-embedding-3-small`). 모델을 바꾸면 `db.EMBEDDING_DIM`과 벡터 인덱스(`python admin.py init-db`)도 바꾸고, 저장된 임베딩을 모두 다시 만들어야 합니다 (Firestore 벡터 최대 2048차원).

## 한도 · 비용

| 항목 | 값 |
| --- | --- |
| 한 번에 보내는 쓰기 수 | 200 (`WRITE_BATCH`. Firestore 한도 500 · 요청 10MiB, 청크 문서는 임베딩 때문에 약 15KB) |
| `in` · `array_contains_any` 값 개수 | 30개씩 나눠서 물음 (`IN_LIMIT`) |
| 무료 한도 (하루) | 읽기 5만 · 쓰기 2만 · 저장 1GiB. 질문 1번 ≈ 읽기 100~250 |
