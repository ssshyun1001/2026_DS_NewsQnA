# 실험 B (이미지 질문) — base / HyDE / Hybrid / HyDE + Hybrid

- 실행: 2026-11-29 14:52 · `python evaluation/retrieval/exp_b_image.py`
- 결과 파일: `20261129_expB_image_questions_base_hyde_bm25hybrid.json` / `.csv`. 같은 설정으로 한 번 더 돌린 결과가 `20261129_expB_image_questions_base_hyde_bm25hybrid_repro.*`에 있다(재현성 확인용).
- 질문: 사진·도표·포스터 속 글자(OCR)로만 답할 수 있는 질문 **26개**. 같은 26개를 두 질문 세트로 돌렸다.
  - `original`: `qa_set.csv`(정돈된 질문)
  - `varied`: `qa_set_hyde_hybrid_varied.csv`(구어체·줄임말 질문)
- 검색어별 개수: 서울여대 10, 삼전 7, 애플 8(Apple 7 + 과일 사과 1), 강남 1
- 뺀 질문 5개: OCR001, OCR002, SAMOCR011, SAMOCR012는 근거 기사가 topic에 없고, OCR005는 근거 기사가 '무관' 판정이다. 어느 방식으로도 검색에 나올 수 없어서 뺐다.
- 설정: 청크 20개 검색 → 기사 순위 10위까지 · RRF k=60 · DB = Firestore 벡터 검색

## 1. 요약

| 질문 세트 | 방식 | Recall@5 | MRR | 평균 검색 시간(초) |
|---|---|---:|---:|---:|
| original | base | 0.500 | 0.391 | 1.02 |
| original | hyde | 0.538 | 0.438 | 2.26 |
| original | **hybrid** | **1.000** | **0.798** | 1.03 |
| original | hyde_hybrid | **1.000** | 0.754 | 2.26 |
| varied | base | 0.423 | 0.375 | 0.95 |
| varied | hyde | 0.654 | 0.575 | 2.26 |
| varied | hybrid | 0.923 | 0.709 | 0.95 |
| varied | **hyde_hybrid** | **0.962** | **0.804** | 2.26 |

## 2. 해석

1. **Hybrid(BM25 결합)의 효과가 가장 크다.** Recall@5가 base 0.50에서 hybrid 1.00으로 올랐다(original 기준). varied에서도 0.42에서 0.92로 올랐다.
   OCR 텍스트에는 고유명사, 숫자, 영문 표기가 많다. 예를 들면 "Swift Student Challenge", "Seoul Spatial", 행사명, 날짜 같은 것들이다. 이런 단어는 임베딩 유사도보다 키워드 일치로 잘 잡힌다.
2. **벡터 검색만 쓰면 이미지 질문의 절반을 놓친다.** base는 original에서 13개를 10위 안에서도 찾지 못했다. 예를 들어 APPLEOCR001·005·011·012, SWUOCR003·007·008·010, OCR007이 그렇다.
   이 질문들은 hybrid로 바꾸면 모두 1~3위 안에 들어온다.
3. **HyDE는 단독으로는 효과가 작고, 구어체 질문에서만 의미가 있다.**
   - original에서는 hyde가 base보다 Recall@5 +0.04 높다. hyde_hybrid는 hybrid보다 MRR이 오히려 낮다(0.754 < 0.798).
   - varied에서는 hyde가 base보다 +0.23 높다. hyde_hybrid는 hybrid보다 Recall@5 +0.04, MRR +0.10 높다. 구어체 질문을 기사 문체로 바꿔 주는 효과로 보인다.
   - 대신 검색 시간이 약 2.2배 걸린다(질문당 1초 → 2.3초).
4. **결론:** 이미지 질문에서도 서비스 기본값인 **hybrid**가 가장 효율적이다. 구어체 질문 비중이 높다면 hyde_hybrid가 약간 낫지만, 그만큼 시간과 LLM 비용이 더 든다.

## 3. 재현성 (두 번 실행 비교)

| 질문 세트 | 방식 | 14:47 R@5 / MRR | 14:52 R@5 / MRR |
|---|---|---|---|
| original | base | 0.500 / 0.391 | 0.500 / 0.391 |
| original | hyde | 0.577 / 0.418 | 0.538 / 0.438 |
| original | hybrid | 1.000 / 0.798 | 1.000 / 0.798 |
| original | hyde_hybrid | 1.000 / 0.779 | 1.000 / 0.754 |
| varied | base | 0.423 / 0.375 | 0.423 / 0.375 |
| varied | hyde | 0.654 / 0.517 | 0.654 / 0.575 |
| varied | hybrid | 0.923 / 0.709 | 0.923 / 0.709 |
| varied | hyde_hybrid | 0.962 / 0.748 | 0.962 / 0.804 |

base와 hybrid는 두 번 모두 똑같다. hyde 계열은 LLM이 가상 기사를 매번 다르게 써서 MRR이 ±0.05 정도 흔들린다. HyDE와 HyDE 없는 방식의 차이가 0.05보다 작다면 의미 있는 차이로 보기 어렵다.

## 4. 질문별 정답 기사 순위 (14:52 실행, `-` = 10위 안에 없음)

| ID | original<br>base | hyde | hybrid | hyde_hybrid | varied<br>base | hyde | hybrid | hyde_hybrid |
|---|---|---|---|---|---|---|---|---|
| OCR007 | - | - | 2 | 2 | - | - | 4 | 4 |
| SWUOCR001 | 1 | 1 | 1 | 2 | 1 | 1 | 1 | 1 |
| SWUOCR002 | 2 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| SWUOCR003 | - | - | 3 | 3 | - | - | 2 | 2 |
| SWUOCR004 | 1 | - | 1 | 4 | 1 | 2 | 1 | 2 |
| SWUOCR005 | 3 | 4 | 4 | 5 | - | 1 | 10 | 1 |
| SWUOCR006 | 1 | 2 | 1 | 2 | 1 | 1 | 1 | 1 |
| SWUOCR007 | - | - | 2 | 2 | - | - | 2 | 2 |
| SWUOCR008 | - | - | 2 | 2 | - | - | 2 | 2 |
| SWUOCR009 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| SWUOCR010 | - | - | 3 | 3 | - | - | 4 | 5 |
| SAMOCR001 | - | 8 | 3 | 1 | - | 5 | 5 | 1 |
| SAMOCR002 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| SAMOCR003 | 2 | 2 | 1 | 1 | 2 | 1 | 1 | 1 |
| SAMOCR004 | 3 | 2 | 1 | 1 | - | 1 | 2 | 1 |
| SAMOCR005 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| SAMOCR006 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |
| SAMOCR007 | 1 | 1 | 1 | 1 | - | 1 | 4 | 1 |
| APPLEOCR001 | - | - | 1 | 1 | - | - | 8 | 8 |
| APPLEOCR005 | - | - | 1 | 1 | - | - | 1 | 1 |
| APPLEOCR006 | - | 1 | 1 | 1 | - | 1 | 1 | 1 |
| APPLEOCR008 | - | - | 2 | 2 | 4 | 4 | 4 | 3 |
| APPLEOCR009 | 2 | 2 | 2 | 2 | 1 | 1 | 1 | 1 |
| APPLEOCR011 | - | - | 1 | 1 | - | - | 1 | 1 |
| APPLEOCR012 | - | - | 1 | 1 | - | - | 1 | 1 |
| APPLEFRUIT001 | - | 1 | 1 | 1 | - | 1 | 1 | 1 |

눈에 띄는 질문
- **varied에서 hybrid로도 5위 밖인 질문:** SWUOCR005(10위), APPLEOCR001(8위). SWUOCR005는 hyde_hybrid에서 1위로 올라온다. APPLEOCR001("애플뮤직 보관함 옮기는 화면에서 뭘 선택하래?")은 구어체 표현이 OCR 글자와 겹치지 않아 hyde_hybrid에서도 8위다.
- **SAMOCR001(도표 속 합작법인 상대):** base로는 못 찾고 hybrid로는 3~5위다. hyde_hybrid에서만 두 세트 모두 1위가 된다.

## 5. 한계

- 질문이 26개뿐이라 질문 1개가 Recall@5를 약 0.04 움직인다.
- 기사 단위로 채점한다. 정답 기사를 찾은 게 이미지(OCR) 청크 덕분인지 본문 청크 덕분인지는 나누지 않았다. 이미지 청크가 실제로 맞았는지는 `python evaluate.py sim`의 `[이미지]` 표시로 따로 확인해야 한다.
- 뺀 5개 질문은 질문 세트의 근거 기사를 고치거나 다시 수집해야 평가에 넣을 수 있다.
