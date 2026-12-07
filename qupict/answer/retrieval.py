"""
[5단계] 검색: 질문에 답할 근거 청크 찾기

  search_topic(topic_id, question, selected)   DB 버전 (Firestore 벡터 검색): 질문 답변은 이걸 쓴다
  build_in_memory_store / retrieve_relevant_articles
                                               FAISS 메모리 버전: 기존 방식, 실험 B의 비교 대상으로 남겨 둠

## DB 버전 (하이브리드: Firestore 벡터 검색 + BM25 키워드 검색)

  1) 검색 문장 만들기   원 질문 (검색어가 없으면 앞에 붙임). 서비스는 LLM 없이 이것만 쓴다
                        (HyDE 가상 문장 · Multi-Query 변형 질문은 실험 비교용으로만 남겨 둠)
  2) 조건 + 벡터 검색       topic(검색어 × 고른 의미) · 판정(관련·보류) · 발행일 기간으로 먼저 좁히고,
                            그 안에서 청크 임베딩 유사도로 찾는다 (db.search_chunks)
  3) 합치기             같은 청크는 여러 검색 문장 중 가장 높은 유사도를 쓴다 (max-pooling)
  4) 기준 미달 버리기   유사도가 RELEVANCE_SIMILARITY_THRESHOLD 미만이면 벡터 쪽 후보에서 뺀다
  5) 키워드 검색        같은 조건의 청크에서 질문 키워드로 BM25 점수 상위 청크 (qupict/answer/bm25.py)
  6) RRF로 합치기       벡터 순위 + BM25 순위 → 상위 k개 (use_hybrid=False면 4)까지만, 예전 방식)

  기사 전체가 아니라 약 500자 청크를 찾으므로, 답변에 넣는 글이 훨씬 짧아진다
  (예전: 기사 최대 10건 × 6,000자 → 지금: 청크 5개 × 약 500자). 답변 LLM 비용도 그만큼 준다.

## 검색 문장 늘리기 (기존 설명)

검색 방식 1 (HyDE, Hypothetical Document Embeddings):
  "제논의 대표는 누구야?" 같은 자연스러운 질문 문장은, 실제 뉴스 기사 본문
  스타일("제논의 고석태 대표는...")과 임베딩 공간에서 꽤 떨어져 있어서,
  질문 텍스트를 그대로 임베딩해 검색하면 관련 기사가 있어도 유사도 threshold를
  못 넘겨 검색이 실패하는 경우가 잦다.
  질문을 그대로 검색하지 않고 LLM으로 "이 질문에 답하는 가상의 뉴스 문장"을 먼저 생성한 뒤
  그 문장으로 검색한다. 가상의 문장은 뉴스 기사와 문체가 비슷해서 실제 관련 기사와의
  임베딩 유사도가 훨씬 높게 나온다.

검색 방식 2 (Multi-Query Retriever):
  LLM으로 같은 질문을 표현이 다른 여러 버전으로 바꿔 쓴 뒤, 각 버전으로 독립적으로 검색하고
  결과를 병합한다 (max-pooling). LLM 호출이 실패하면 원 질문/HyDE 검색만으로 안전하게 폴백한다.
"""
from __future__ import annotations

from langchain_core.documents import Document
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate
from langchain_community.vectorstores import FAISS

from qupict.utils import timing
from qupict.answer.bm25 import rrf_fuse
from qupict.utils.concurrency import map_parallel, run_parallel, timed_call
from qupict.core.llm import get_chat_model, get_embeddings
from qupict.core.config import settings
from qupict.core.schemas import Article, SelectedSense

SEARCH_STATUSES = ("관련", "보류")   # 검색 대상 판정 (indexing.INDEX_STATUSES와 같게)
DEFAULT_TOP_K_CHUNKS = 5

_HYDE_SYSTEM_PROMPT = """\
당신은 검색 품질을 높이기 위한 보조 도구입니다.
사용자의 질문에 대해, 만약 이 질문에 답하는 뉴스 기사가 실제로 존재한다면
어떤 문장으로 쓰여 있을지 가상의 문장을 1~2개 작성하세요.

규칙:
- 사실 여부는 중요하지 않습니다. 오직 검색 임베딩 품질을 높이기 위한 용도입니다.
- 뉴스 기사체("~다.", "~라고 밝혔다.")로, 질문의 핵심 키워드를 반드시 포함해 작성하세요.
- 주제 맥락이 주어지면 그 맥락에 맞는 문장을 작성하세요 (다른 동명이인이나 다른 대상으로
  빗나가지 않도록 주의).
- 다른 설명 없이 가상의 문장만 출력하세요.
"""

_hyde_prompt = ChatPromptTemplate.from_messages(
    [
        ("system", _HYDE_SYSTEM_PROMPT),
        ("human", "주제 맥락: {topic}\n질문: {question}"),
    ]
)

_hyde_chain = None


def _get_hyde_chain():
    global _hyde_chain
    if _hyde_chain is None:
        llm = get_chat_model(temperature=0.3)
        _hyde_chain = _hyde_prompt | llm | StrOutputParser()
    return _hyde_chain


def _build_search_text(question: str, topic: str = "", use_hyde: bool = True) -> str:
    """HyDE: 질문을 가상의 기사 문장으로 확장해 검색용 텍스트를 만든다.

    use_hyde=False면 원래 질문 텍스트를 그대로 반환한다 (ablation 비교용).
    LLM 호출이 실패하면 원래 질문 텍스트로 안전하게 폴백한다.
    """
    if not use_hyde:
        return question
    try:
        hypothetical = _get_hyde_chain().invoke({"question": question, "topic": topic or "(없음)"})
        # 원래 질문도 함께 포함해, 가상의 문장이 핵심에서 벗어나도 원 질문의 정보가 남게 한다.
        return f"{question}\n{hypothetical}"
    except Exception:
        return question


_MULTI_QUERY_SYSTEM_PROMPT = """\
당신은 검색 재현율(recall)을 높이기 위한 보조 도구입니다.
주어진 질문과 의미는 같지만 표현(단어, 문장 구조, 관점)이 다른 질문 2개를 작성하세요.

규칙:
- 같은 정보를 묻는 질문이어야 하지만, 원래 질문과 표현이 겹치지 않게 다르게 쓰세요.
- 주제 맥락이 주어지면 그 맥락에서 벗어나지 않게 작성하세요 (다른 동명이인이나
  다른 대상으로 빗나가지 않도록 주의).
- 각 질문을 한 줄에 하나씩, 번호나 다른 설명 없이 질문 문장만 출력하세요.
"""

_multi_query_prompt = ChatPromptTemplate.from_messages(
    [
        ("system", _MULTI_QUERY_SYSTEM_PROMPT),
        ("human", "주제 맥락: {topic}\n질문: {question}"),
    ]
)

_multi_query_chain = None

_MULTI_QUERY_VARIANT_COUNT = 2


def _get_multi_query_chain():
    global _multi_query_chain
    if _multi_query_chain is None:
        llm = get_chat_model(temperature=0.5)
        _multi_query_chain = _multi_query_prompt | llm | StrOutputParser()
    return _multi_query_chain


def _generate_query_variants(question: str, topic: str = "") -> list[str]:
    """Multi-Query: 같은 질문을 다른 표현으로 바꿔 쓴 변형 질문들을 생성한다.

    LLM 호출이 실패하면 빈 리스트를 반환한다 (원 질문/HyDE 검색만으로 계속 진행,
    변형 질문 생성 실패가 전체 검색을 막지 않도록 안전하게 폴백한다).
    """
    try:
        raw = _get_multi_query_chain().invoke({"question": question, "topic": topic or "(없음)"})
        variants = [line.strip() for line in raw.splitlines() if line.strip()]
        return variants[:_MULTI_QUERY_VARIANT_COUNT]
    except Exception:
        return []


def topic_context(selected: SelectedSense) -> str:
    """HyDE·Multi-Query에 줄 주제 맥락. 고른 의미의 정의까지 넣어 다른 의미로 빗나가지 않게 한다.
    예: "강남 (방송인 강남: 가수 겸 방송인 강남, 그룹 M.I.B 출신 …)"
    직접 입력한 의미는 사용자가 설명한 대상 기준 (qa.answer_subject와 같은 글). """
    if selected.sense.is_custom:
        from qupict.answer.qa import answer_subject
        return answer_subject(selected)
    return f"{selected.query} ({selected.sense.name}: {selected.sense.definition})"


def with_subject(question: str, selected: SelectedSense) -> str:
    """검색에 쓸 질문 문장. 질문에 검색어(또는 별칭)가 없으면 앞에 검색어를 붙인다 (LLM 없이).
    예: 검색어 "강남" + "최근 근황은?" → "강남 최근 근황은?"

    "와이프가 누군데?"처럼 주어가 빠진 질문은 그대로 임베딩하면 기사 문장과 멀다.
    측정(2026-11-14, 방송인 강남 · HyDE 없이 질문만 검색): 가장 가까운 청크 유사도
      "최근 근황은?" 0.24 → "강남 최근 근황은?" 0.52 (기준 0.5를 넘어 근거가 생김)
      "와이프가 누군데?" 0.26 → "강남 와이프가 누군데?" 0.37
    HyDE · Multi-Query(LLM)가 주제 맥락으로 이 일을 대신 해 주지만, LLM이 실패하거나 끈 경우에도 빗나가지 않게 한다."""
    if any(term in question for term in [*selected.match_terms, selected.subject_name]):
        return question
    return f"{selected.subject_name} {question}"     # 직접 입력이면 사용자가 설명한 대상 이름


def build_search_texts(question: str, context: str, use_hyde: bool = True,
                       use_multi_query: bool = True) -> list[str]:
    """검색에 쓸 문장 목록: [원 질문(+HyDE 가상 문장), 변형 질문 …]

    HyDE와 Multi-Query는 서로의 결과가 필요 없으므로 두 LLM 호출을 동시에 보낸다.
    (예전: HyDE가 끝나야 Multi-Query 시작 → 두 호출 시간의 합. 지금: 둘 중 긴 쪽만큼)
    결과 목록과 순서는 예전과 같다.
    """
    if not use_multi_query:
        with timing.timed("HyDE 가상 문장(LLM)" if use_hyde else "HyDE 끔"):
            return [_build_search_text(question, context, use_hyde=use_hyde)]
    with timing.timed("HyDE + Multi-Query(LLM, 동시)") as t:
        (hyde, hyde_sec), (variants, mq_sec) = run_parallel(
            lambda: timed_call(_build_search_text, question, context, use_hyde=use_hyde),
            lambda: timed_call(_generate_query_variants, question, context),
        )
        t.note = f"HyDE {hyde_sec:.2f}초 · Multi-Query {mq_sec:.2f}초, 변형 {len(variants)}개"
    return [hyde, *variants]


# ---------------------------------------------------------------------------
# DB 버전 (Firestore 벡터 검색)
# ---------------------------------------------------------------------------

def search_topic(
    topic_id: int,
    question: str,
    selected: SelectedSense,
    k: int = DEFAULT_TOP_K_CHUNKS,
    period_days: int | None = None,
    use_hyde: bool = False,
    use_multi_query: bool = False,
    use_hybrid: bool = True,
    similarity_threshold: float | None = None,
    statuses: tuple[str, ...] = SEARCH_STATUSES,
    history: str = "",
) -> list:
    """topic 안에서 질문에 답할 청크를 최대 k개 찾는다. (db.ChunkHit 목록)

    서비스(web.py · run.py) = Hybrid만 (실험 exp_b_hyde_hybrid의 "hybrid"가 가장 좋았음, qupict/answer/bm25.py 참고):
      질문 그대로 벡터 검색(유사도 기준값 통과 청크) + 키워드 검색(BM25)을 RRF로 합쳐 상위 k개.
      검색에 LLM을 쓰지 않는다 (HyDE · Multi-Query 끔).
      use_hybrid=False면 예전처럼 벡터 검색만 (유사도 높은 순). 실험 B는 방식을 직접 넘긴다.

    use_hyde · use_multi_query: 서비스에서는 끔. 실험 비교(exp_b_retrieval · exp_b_hyde_hybrid)용으로만 남겨 둠
              (HyDE는 hybrid에 더해도 나아지지 않고 1.4초 느렸다, Multi-Query는 시간 대비 효과가 작았다)
    period_days: 질문하는 시점 기준 최근 며칠 안에 발행된 기사만 (기획안: "SQL로 최근 30일 기사만 가져온 뒤 벡터 검색")
    history: 앞서 한 질문·답변 (qa.history_text). HyDE · Multi-Query의 주제 맥락에 붙여서
             "그 사람 직업은?"처럼 앞 답변을 가리키는 질문도 그 대상으로 검색 문장을 만들게 한다
    """
    threshold = settings.relevance_similarity_threshold if similarity_threshold is None else similarity_threshold
    context = topic_context(selected)
    if history:
        context += f"\n이전 대화 (질문의 '그', '그 사람' 등이 가리키는 대상을 찾는 데 쓸 것):\n{history}"
        # 이전 대화가 있으면 검색어를 붙이지 않는다: "그 사람 직업은?"(앞 답변의 이상화)에 "강남"을 붙이면
        # HyDE · 변형 질문이 "강남의 직업"으로 바꿔 써서 빗나갔다 (측정 2026-11-14). 가리키는 대상은 이전 대화로 찾게 둔다
        search_question = question
    else:
        search_question = with_subject(question, selected)
    texts = build_search_texts(search_question, context, use_hyde, use_multi_query)
    with timing.timed("검색 문장 임베딩") as t:
        vectors = get_embeddings().embed_documents(texts)
        t.note = f"문장 {len(texts)}개"
    with timing.timed("벡터 검색(DB)") as t:
        hits = search_vectors(topic_id, vectors, k * 3, period_days, statuses)
        t.note = f"DB 쿼리 {len(vectors)}번(동시에), 후보 {len(hits)}개"
    dense = [h for h in hits if h.similarity >= threshold]
    if not use_hybrid:
        return dense[:k]
    with timing.timed("키워드 검색(BM25)") as t:
        try:
            lexical = lexical_search(topic_id, search_question, k * 3, period_days, statuses)
        except Exception as e:                       # 키워드 검색이 실패해도 벡터 검색 결과로 답한다
            print(f"  [경고] 키워드 검색(BM25) 실패 ({type(e).__name__}). 벡터 검색 결과만 쓴다")
            lexical = []
        t.note = f"후보 {len(lexical)}개"
    return rrf_fuse(dense, lexical)[:k]


def warm_up_search(topic_id: int, statuses: tuple[str, ...] = SEARCH_STATUSES) -> None:
    """질문을 받기 전에 BM25 인덱스를 미리 만들어 둔다 (web.py가 준비를 마친 뒤 따로 돌린다).
    처음 만들 때 topic 크기에 따라 몇 초 걸리므로, 첫 질문이 그만큼 늦어지지 않게 한다. 실패해도 질문 때 다시 만든다."""
    from qupict.answer import bm25

    try:
        bm25.topic_index(topic_id, statuses)
    except Exception as e:
        print(f"  [경고] 키워드 검색(BM25) 인덱스 미리 만들기 실패 ({type(e).__name__}). 첫 질문 때 다시 만든다")


def lexical_search(topic_id: int, question: str, limit: int, period_days: int | None = None,
                   statuses: tuple[str, ...] = SEARCH_STATUSES) -> list:
    """하이브리드 검색의 키워드(BM25) 쪽 (qupict/answer/bm25.py). 테스트에서 바꿔 끼우기 쉽게 따로 둔다."""
    from qupict.answer import bm25

    return bm25.search(topic_id, question, limit, period_days, statuses)


def oldest_searchable_date(topic_id: int, period_days: int | None = None,
                           statuses: tuple[str, ...] = SEARCH_STATUSES):
    """질문할 때 검색되는 기사(search_topic과 같은 조건: topic · 판정 · 발행일 기간 · 청크 있음) 중
    가장 오래된 발행일. 없으면 None. 답변에서 "○○부터 오늘까지의 기사 중에서 못 찾았다"고 밝힐 때 쓴다."""
    return searchable_stats(topic_id, period_days, statuses)[1]


def searchable_stats(topic_id: int, period_days: int | None = None,
                     statuses: tuple[str, ...] = SEARCH_STATUSES):
    """질문할 때 검색되는 기사(search_topic과 같은 조건: topic · 판정 · 발행일 기간 · 청크 있음)의
    (기사 수, 가장 오래된 발행일). 없으면 (0, None).
    web.py는 준비를 시작할 때 이 값으로 "DB에 저장된 기사로 바로 답할 수 있는지" 본다.

    실제 조회는 db.searchable_stats (기간 계산은 db.search_chunks와 같은 db._window)."""
    from qupict.core import db

    return db.searchable_stats(topic_id, period_days, statuses)


def search_vectors(topic_id: int, vectors: list[list[float]], per_vector: int,
                   period_days: int | None = None,
                   statuses: tuple[str, ...] = SEARCH_STATUSES) -> list:
    """검색 문장 임베딩 여러 개로 각각 찾고 합친다 (기준값 없이, 유사도 높은 순).

    같은 청크가 여러 문장에서 나오면 가장 높은 유사도를 쓴다 (max-pooling).
    search_topic과 유사도 확인 도구(evaluation/retrieval/similarity.py)가 같이 쓴다.

    문장마다 DB 검색(find_nearest 1번)을 동시에 보낸다. 합치는 순서는 예전과 같아서
    (문장 순서대로) 결과도 같다.
    """
    from qupict.core import db

    results = map_parallel(
        lambda vec: db.search_chunks(topic_id, vec, k=per_vector, period_days=period_days, statuses=statuses),
        vectors,
    )
    best: dict[tuple[str, str], object] = {}       # (기사 link, 청크 내용) → 가장 높은 유사도의 hit
    for vec_hits in results:
        for hit in vec_hits:
            key = (hit.article.link, hit.content)
            if key not in best or hit.similarity > best[key].similarity:
                best[key] = hit
    return sorted(best.values(), key=lambda h: -h.similarity)


# ---------------------------------------------------------------------------
# FAISS 메모리 버전 (DB가 없을 때 · 실험 B 비교용)
# ---------------------------------------------------------------------------

def build_in_memory_store(articles: list[Article]) -> FAISS:
    """중복 제거된 기사들로 임시 FAISS 인메모리 인덱스를 만든다."""
    documents = [
        Document(
            page_content=f"{a.title}\n{a.content}",
            metadata={"link": a.link, "title": a.title, "press": a.press or ""},
        )
        for a in articles
    ]

    if not documents:
        raise ValueError("벡터 스토어를 만들 기사가 없습니다. 검색/크롤링 결과를 확인하세요.")

    # 이미 계산된 임베딩이 있으면 재사용하여 API 호출을 절약한다.
    if all(a.embedding is not None for a in articles):
        text_embedding_pairs = [
            (f"{a.title}\n{a.content}", a.embedding) for a in articles
        ]
        store = FAISS.from_embeddings(
            text_embeddings=text_embedding_pairs,
            embedding=get_embeddings(),
            metadatas=[doc.metadata for doc in documents],
        )
    else:
        store = FAISS.from_documents(documents, get_embeddings())

    return store


def retrieve_relevant_articles(
    store: FAISS,
    articles: list[Article],
    question: str,
    topic: str = "",
    top_k: int | None = None,
    similarity_threshold: float | None = None,
    use_hyde: bool = False,
    use_multi_query: bool = False,
) -> list[Article]:
    """
    질문과 코사인 유사도가 similarity_threshold 이상인 기사만, 최대 top_k개까지 반환한다.

    top_k는 "정확히 이 개수를 채운다"가 아니라 상한(cap)이다. threshold를 통과한
    기사가 top_k보다 적으면 그만큼만, 하나도 없으면 빈 리스트를 반환한다.

    DB가 없을 때 쓰는 메모리 버전 검색이다. 기본은 질문 그대로 벡터 검색만 한다 (BM25는 DB 버전에만 있음).
    use_hyde · use_multi_query는 실험 B(exp_b_retrieval)에서 비교할 때만 켠다.

    검색 텍스트는 다음을 모두 포함한다 (use_multi_query=True일 때):
      1. 원 질문 + HyDE 가상 문장 (_build_search_text 결과, use_hyde로 on/off)
      2. LLM이 생성한 표현이 다른 변형 질문들 (_generate_query_variants)
    각 검색 텍스트로 독립적으로 FAISS 검색을 수행한 뒤, 기사별로 여러 쿼리 중
    가장 높은 코사인 유사도(max-pooling)를 채택해 병합한다. 이렇게 하면 어떤
    질문 표현이든 하나라도 특정 기사와 잘 맞으면 그 기사가 채택될 수 있어
    재현율이 높아진다.

    FAISS의 기본 인덱스(IndexFlatL2)는 유클리드 거리의 제곱을 점수로 반환한다.
    text-embedding-3-small은 단위 벡터(norm=1)를 반환하므로 다음 항등식이 성립한다:
        ||a - b||^2 = 2 - 2*cos_sim  =>  cos_sim = 1 - (score / 2)
    이를 이용해 L2 점수를 사람이 해석하기 쉬운 코사인 유사도(0~1)로 환산한다.
    """
    top_k = top_k or settings.top_k_articles
    similarity_threshold = (
        similarity_threshold
        if similarity_threshold is not None
        else settings.relevance_similarity_threshold
    )

    search_texts = [_build_search_text(question, topic, use_hyde=use_hyde)]

    if use_multi_query:
        search_texts.extend(_generate_query_variants(question, topic))

    # threshold 필터링 후에도 top_k를 채울 수 있도록, 넉넉하게 더 넓은 범위를 우선 검색한다.
    search_k = min(len(articles), max(top_k * 3, 10))

    link_to_article = {a.link: a for a in articles}
    # 기사(link)별로 여러 검색 쿼리 중 가장 높은 코사인 유사도를 채택한다 (max-pooling).
    best_scores: dict[str, float] = {}

    for search_text in search_texts:
        docs_with_scores = store.similarity_search_with_score(search_text, k=search_k)
        for doc, l2_score in docs_with_scores:
            cosine_sim = 1.0 - (l2_score / 2.0)
            link = doc.metadata.get("link")
            if link is None:
                continue
            if link not in best_scores or cosine_sim > best_scores[link]:
                best_scores[link] = cosine_sim

    scored: list[tuple[float, Article]] = []
    for link, cosine_sim in best_scores.items():
        if cosine_sim < similarity_threshold:
            continue
        article = link_to_article.get(link)
        if article is not None:
            scored.append((cosine_sim, article))

    # 유사도 높은 순으로 정렬 후 top_k개까지만 채택
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [article for _, article in scored[:top_k]]