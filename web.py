"""
QuPicT 뉴스 Q&A 웹 서비스

브라우저는 준비 작업의 진행 상황을 조회하다가 세션이 열리면 대기 중인 질문을 보낸다.
DB에 검색할 기사가 있으면 수집 중에도 답할 수 있다. 새 기사는 본문과 이미지 처리가 끝난 뒤 반영한다.
LLM·임베딩 요청의 동시 실행 한도는 서버 전체에서 공유한다.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import queue
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from qupict.utils.cli import setup_console
from qupict.core.config import settings, validate_settings
from qupict.core.schemas import Answer, SelectedSense, SenseCandidates

setup_console()

WEB_DIR = Path(__file__).parent / "web"

app = FastAPI(title="QuPicT 뉴스 Q&A")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.middleware("http")
async def _always_check_for_new_screen(request, call_next):
    """배포 후 브라우저가 이전 화면 파일을 계속 쓰지 않도록 캐시를 재검증한다."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# 준비 작업과 질문 세션

@dataclass
class Job:
    label: str
    status: str = "running"            # running / done / error
    logs: list[str] = field(default_factory=list)
    session_id: Optional[str] = None
    error: str = ""
    images: str = ""                   # 준비 완료 뒤 이미지 → 글(OCR·VLM): "" 안 함 / running / done
    hot: str = ""                      # 준비 완료 뒤 많이 보도된 기사 Top 5: "" 아직 / running / done / error
    hot_articles: list[dict] = field(default_factory=list)
    elapsed: float = 0.0  # 준비 시간(초)
    last_seen: float = field(default_factory=time.time)  # 마지막 진행 상황 조회 시각
    left: bool = False  # 준비 도중 떠난 사용자의 세션 생성을 막는다.
    db_articles: Optional[int] = None  # None이면 미확인 또는 메모리 모드, 0이면 검색 가능한 기존 기사가 없다.
    basis: Optional["Basis"] = None


_KST = timezone(timedelta(hours=9))  # 서버 시간대와 관계없이 한국 시간으로 표시한다.


def _day(at: datetime) -> str:
    k = at.astimezone(_KST) if at.tzinfo else at
    return f"{k.month}월 {k.day}일"


def _when(at: datetime) -> str:
    k = at.astimezone(_KST) if at.tzinfo else at
    return f"{k.month}월 {k.day}일 {k:%H:%M}"


@dataclass
class Basis:
    """db는 준비 전에 저장돼 있던 기사, fresh는 이번 수집까지 반영한 상태다."""
    stage: str = "db"
    db_articles: int = 0
    db_collected_at: Optional[datetime] = None
    fresh_at: Optional[datetime] = None

    def payload(self) -> dict:
        if self.stage == "db":
            when = f"{_when(self.db_collected_at)}까지 수집해 " if self.db_collected_at else "예전에 "
            note = (f"{when}DB에 저장해 둔 기사를 참고한 답변입니다. "
                    "새 기사는 아직 모으는 중입니다.")
        else:
            note = f"{_when(self.fresh_at)}에 새로 모은 기사까지 참고한 답변입니다." if self.fresh_at else ""
        return {"stage": self.stage, "note": note}


class NotInDbYet(Exception):
    """기존 기사에 근거가 없어 재질문이 필요한 경우. 이 질문은 대화 기록에 남기지 않는다."""


@dataclass
class Session:
    """후속 질문에서 앞선 답변을 참조할 수 있도록 대화를 세션별로 보관한다."""
    label: str
    mode: str
    answer_fn: Callable[[str, Optional[Callable[[str], None]], str], Answer]
    turns: list[tuple[str, str]] = field(default_factory=list)
    last_used: float = field(default_factory=time.time)  # 세션 만료 기준
    basis: Optional[Basis] = None      # DB 버전: 답변이 참고한 기사 시점 (메모리 버전은 None)

    def ask(self, question: str, on_token: Optional[Callable[[str], None]] = None) -> Answer:
        from qupict.answer.qa import history_text

        with _lock:
            self.last_used = time.time()
            history = history_text(self.turns)
        answer = self.answer_fn(question, on_token, history)
        with _lock:
            self.turns.append((question, answer.answer))
        return answer


_candidates: dict[str, SenseCandidates] = {}   # 검색어 → 의미 후보 (선택할 때 다시 쓴다)
_jobs: dict[str, Job] = {}
_sessions: dict[str, Session] = {}
_lock = threading.Lock()
# 같은 대상의 기사를 동시에 판정하거나 임베딩하지 않도록 준비 작업을 직렬화한다.
_topic_locks: dict[tuple[str, str], threading.Lock] = {}


@dataclass
class _Prepared:
    """같은 대상의 준비 작업을 기다린 요청이 재사용할 결과."""
    topic_id: int
    period_days: int
    max_articles: int


_recent_prepared: dict[tuple[str, str], _Prepared] = {}


def _topic_key(selected: SelectedSense) -> tuple[str, str]:
    return (selected.query, selected.sense.name)


def _topic_lock(selected: SelectedSense) -> threading.Lock:
    with _lock:
        return _topic_locks.setdefault(_topic_key(selected), threading.Lock())


_query_locks: dict[str, threading.Lock] = {}     # 검색어 → 잠금 (의미 후보를 한 번에 한 명만 만들게)


def _query_lock(query: str) -> threading.Lock:
    with _lock:
        return _query_locks.setdefault(query, threading.Lock())


# 페이지를 떠나면 작업과 세션을 메모리에서 지운다. 이탈 신호가 없으면 만료 시간으로 정리한다.

IDLE_SECONDS = 60 * 60  # 작업·세션의 유휴 만료 시간(초)


def _forget(job_id: str = "", session_id: str = "") -> None:
    """진행 중인 준비는 끝까지 두되, 사용자가 떠난 뒤에는 세션을 열지 않는다."""
    with _lock:
        job = _jobs.pop(job_id, None) if job_id else None
        if job is not None:
            job.left = True
            if job.session_id:
                _sessions.pop(job.session_id, None)
        if session_id:
            _sessions.pop(session_id, None)


def _sweep(now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    with _lock:
        # 준비가 끝난 뒤에도 질문은 이어질 수 있어 작업과 세션의 만료 시간을 따로 본다.
        for jid in [jid for jid, j in _jobs.items() if now - j.last_seen > IDLE_SECONDS]:
            _jobs.pop(jid).left = True
        for sid in [sid for sid, s in _sessions.items() if now - s.last_used > IDLE_SECONDS]:
            _sessions.pop(sid)


# 요청 형식

class SensesRequest(BaseModel):
    query: str = Field(min_length=1)


class PrepareRequest(BaseModel):
    query: str = Field(min_length=1)
    period_days: int = Field(ge=1, le=365)
    sense_index: Optional[int] = None  # 0부터 시작하는 후보 번호
    sense_name: str = ""  # 선택 횟수에 따라 순서가 바뀔 수 있어 이름을 우선한다.
    custom_description: str = ""
    max_articles: int = Field(default=100, ge=1, le=500)


class LeaveRequest(BaseModel):
    job_id: str = ""
    session_id: str = ""


class AskRequest(BaseModel):
    session_id: str
    question: str = Field(min_length=1)


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/info")
def info() -> dict:
    return {"has_db": settings.has_db, "chat_model": settings.chat_model}


# 의미 선택

@app.post("/api/senses")
def senses(req: SensesRequest) -> dict:
    from qupict.prepare.sense import load_sense_candidates

    query = req.query.strip()
    # 다른 요청을 기다렸다면 그 요청에서 방금 만든 후보를 재사용한다.
    query_lock = _query_lock(query)
    waited = not query_lock.acquire(blocking=False)
    if waited:
        query_lock.acquire()
    try:
        with _lock:
            just_made = _candidates.get(query) if waited else None
        if just_made is not None:
            candidates, source = just_made, "다른 사용자가 방금 만든 후보"
        else:
            candidates, source = load_sense_candidates(query)
            with _lock:
                _candidates[query] = candidates
    finally:
        query_lock.release()
    return {
        "query": query,
        "source": source,
        "senses": [{"name": s.name, "definition": s.definition,
                    "aliases": s.aliases, "related_terms": s.related_terms,
                    "is_custom": s.is_custom, "use_count": candidates.use_counts.get(s.name, 0)}
                   for s in candidates.senses],
    }


def _select(req: PrepareRequest) -> SelectedSense:
    """선택 이력 저장이 준비를 늦추지 않도록 별도 스레드에 맡긴다."""
    from qupict.prepare import sense

    query = req.query.strip()
    with _lock:
        candidates = _candidates.get(query)
    if candidates is None:
        candidates, _ = sense.load_sense_candidates(query)
    selected = _choose(req, candidates)
    _remember_thread(sense.remember_selection, candidates, selected).start()
    return selected


def _remember_thread(fn, *args) -> threading.Thread:
    return threading.Thread(target=fn, args=args, daemon=True)


def _choose(req: PrepareRequest, candidates) -> SelectedSense:
    from qupict.prepare.sense import select_described_sense, select_sense

    if req.sense_name:
        names = [s.name for s in candidates.senses]
        if req.sense_name not in names:
            raise HTTPException(400, "의미 후보가 바뀌었습니다. 검색어를 다시 입력해 주세요.")
        return select_sense(candidates, names.index(req.sense_name))
    if req.sense_index is not None:
        if not 0 <= req.sense_index < len(candidates.senses):
            raise HTTPException(400, "의미 후보 번호가 맞지 않습니다. 검색어를 다시 입력해 주세요.")
        return select_sense(candidates, req.sense_index)
    desc = req.custom_description.strip()
    if not desc:
        raise HTTPException(400, "의미를 고르거나, 찾고 싶은 대상을 직접 설명해 주세요.")
    return select_described_sense(candidates, desc)


# 기사 준비

def _run_job(job_id: str, selected: SelectedSense, req: PrepareRequest, memory: bool) -> None:
    from qupict.prepare import hot

    job = _jobs[job_id]
    start = time.perf_counter()

    def log(line: str) -> None:
        job.logs.append(f"[{time.perf_counter() - start:5.1f}초] {line}")

    def open_session(answer_fn, basis: Optional[Basis] = None) -> None:
        """기존 기사로 먼저 연 세션은 준비가 끝나도 유지해 대화를 이어 간다."""
        session_id = uuid.uuid4().hex
        with _lock:
            if job.left or job.session_id:
                return
            _sessions[session_id] = Session(job.label, "메모리" if memory else "DB", answer_fn, basis=basis)
            job.basis = basis
            job.session_id = session_id

    try:
        if memory:
            from qupict.answer.qa import answer_period, answer_subject, generate_answer, oldest_date
            from qupict.answer.retrieval import retrieve_relevant_articles
            from run import collect_news

            news = asyncio.run(collect_news(selected, req.period_days, req.max_articles, log=log))
            if news is None:
                raise RuntimeError("질문에 쓸 기사가 없습니다. 다른 검색어·의미·기간으로 다시 시도해 주세요.")
            oldest = oldest_date(news.articles)
            find_hot = lambda: hot.top_duplicated(news.articles, news.duplicates, pool=news.pool)

            def answer_fn(question: str, on_token=None, history: str = "") -> Answer:
                relevant = retrieve_relevant_articles(news.store, news.articles, question, topic=news.topic)
                return generate_answer(question, relevant, on_token=on_token, subject=answer_subject(selected),
                                       period=answer_period(oldest), history=history)
        else:
            from qupict.answer.qa import NO_HISTORY, answer_period, answer_subject, generate_answer_from_chunks
            from qupict.answer.retrieval import search_topic, warm_up_search
            from run import oldest_searchable_or_none, prepare_topic, wait_after_prepare

            # 먼저 연 세션도 수집이 끝나면 갱신된 대상과 기간으로 검색한다.
            current: dict = {"topic_id": None, "oldest": None}
            basis = Basis()

            def answer_fn(question: str, on_token=None, history: str = NO_HISTORY) -> Answer:
                stage = basis.stage  # 검색 도중 준비가 끝나도 이번 답변은 검색 시작 시점을 따른다.
                hits = search_topic(current["topic_id"], question, selected, period_days=req.period_days,
                                    history="" if history == NO_HISTORY else history)
                answer = lambda tokens: generate_answer_from_chunks(
                    question, hits, on_token=tokens, subject=answer_subject(selected),
                    period=answer_period(current["oldest"]), history=history)
                if stage != "db":
                    return answer(on_token)
                # 기존 기사로 답할 때는 인용 여부를 먼저 확인해야 해서 완성된 답변을 한 번에 보낸다.
                if not hits:
                    raise NotInDbYet()
                result = answer(None)
                if not result.cited:
                    raise NotInDbYet()
                if on_token:
                    on_token(result.answer)
                return result

            # 기존 기사 조회와 새 기사 준비를 동시에 시작한다.
            early = threading.Thread(target=_open_from_db, daemon=True,
                                     args=(job, selected, req.period_days, current, basis,
                                           lambda: open_session(answer_fn, basis), log))
            early.start()

            # 기다린 작업의 기간과 기사 수 상한이 이번 요청을 모두 충족해야 결과를 재사용한다.
            key = _topic_key(selected)
            topic_lock = _topic_lock(selected)
            waited = not topic_lock.acquire(blocking=False)
            if waited:
                log("같은 검색어 · 의미를 다른 사용자가 준비하고 있어서, 끝나기를 기다립니다.")
                topic_lock.acquire()
            try:
                recent = _recent_prepared.get(key) if waited else None
                if recent and recent.period_days >= req.period_days and recent.max_articles >= req.max_articles:
                    topic_id = recent.topic_id
                    log("다른 사용자가 방금 준비를 마쳐서, 그 결과를 그대로 씁니다 (수집 · 판정 · 인덱싱 건너뜀).")
                else:
                    prepared = asyncio.run(prepare_topic(selected, req.period_days, req.max_articles, log=log))
                    wait_after_prepare(log=log, wrote=prepared.wrote)
                    topic_id = prepared.topic_id
                    _recent_prepared[key] = _Prepared(topic_id, req.period_days, req.max_articles)
            finally:
                topic_lock.release()
            early.join()  # 기존 기사 조회가 나중에 새 값을 덮어쓰지 않도록 기다린다.
            # 첫 질문에서 BM25 인덱스를 만드는 시간을 줄인다.
            threading.Thread(target=warm_up_search, args=(topic_id,), daemon=True).start()
            current["topic_id"] = topic_id
            current["oldest"] = oldest_searchable_or_none(topic_id, req.period_days)
            find_hot = lambda: hot.top_duplicated_db(topic_id, req.period_days)

        if not memory:
            from run import image_text_mode
            job.images = "running" if image_text_mode() else ""  # 화면이 조회를 멈추지 않도록 후속 작업 상태를 done보다 먼저 설정한다.
        job.hot = "running"
        job.elapsed = time.perf_counter() - start
        job.status = "done"
        after_images = ("새 기사까지 넣어 답합니다." if job.session_id else "질문에 답합니다.")
        log(f"준비 완료! (총 {job.elapsed:.1f}초)"
            + (f" 이미지 속 글자 읽기가 끝나면 {after_images}" if job.images == "running" else ""))
    except Exception as e:
        traceback.print_exc()
        job.error = str(e) or type(e).__name__
        job.status = "error"
        log(f"[오류] {job.error}")
        return

    # Top 5 요약이 끝날 때까지 질문이 밀리지 않도록 별도 스레드에서 처리한다.
    def make_hot() -> None:
        try:
            job.hot_articles = [_hot_payload(h) for h in hot.summarize(find_hot())]
            job.hot = "done"
        except Exception as e:
            traceback.print_exc()
            log(f"[많이 보도된 기사] 실패해서 건너뜁니다 ({type(e).__name__}: {e})")
            job.hot = "error"

    threading.Thread(target=make_hot, daemon=True).start()

    try:
        if job.images == "running":
            from run import add_image_text
            try:
                asyncio.run(add_image_text(topic_id, log=log, note=f"끝나면 {after_images}"))
            except Exception as e:
                traceback.print_exc()
                log(f"[이미지] 실패해서 건너뜁니다 ({type(e).__name__}: {e})")
    finally:
        # 화면이 이미지 처리 완료를 확인하기 전에 세션과 답변 기준을 갱신한다.
        if memory:
            open_session(answer_fn)
            log("이제 질문할 수 있습니다.")
        else:
            early_opened = job.session_id is not None
            basis.fresh_at = datetime.now(timezone.utc)
            basis.stage = "fresh"
            open_session(answer_fn, basis)
            log("새 기사까지 모두 저장했습니다. 이제부터 답변은 새로 모은 기사까지 참고합니다." if early_opened
                else "이제 질문할 수 있습니다.")
        if job.images == "running":
            job.images = "done"


def _open_from_db(job: Job, selected: SelectedSense, period_days: int, current: dict, basis: Basis,
                  open_early: Callable[[], None], log: Callable[[str], None]) -> None:
    """기간 내에 검색 가능한 관련·보류 기사가 있으면 수집이 끝나기 전에 세션을 연다."""
    from qupict.core import db
    from qupict.answer.retrieval import searchable_stats, warm_up_search

    try:
        record = db.get_topic(selected.query, selected.sense.name)
        count, oldest = searchable_stats(record.id, period_days) if record else (0, None)
        job.db_articles = count
        if not count:
            log("DB에 저장된 관련 기사가 없어서, 새 기사를 모아 저장한 뒤에 답합니다.")
            return
        current.update(topic_id=record.id, oldest=oldest)
        basis.db_articles, basis.db_collected_at = count, record.last_collected_at
        threading.Thread(target=warm_up_search, args=(record.id,), daemon=True).start()
        open_early()
        log("새 기사 수집 · 정리가 끝나면 그 기사까지 넣어 답합니다.")
    except Exception as e:
        traceback.print_exc()
        job.db_articles = 0
        log(f"[DB 재사용] 저장된 기사 확인에 실패해서, 새 기사를 저장한 뒤에 답합니다 ({type(e).__name__})")


def _hot_payload(h) -> dict:
    day = lambda d: d.strftime("%Y-%m-%d") if d else ""
    return {"title": h.title, "link": h.link, "press": h.press or "알 수 없음",
            "pub_date": day(h.pub_date), "duplicates": h.duplicates, "summary": h.summary,
            "similar": [{"title": s.title, "link": s.link, "press": s.press or "알 수 없음",
                         "pub_date": day(s.pub_date)} for s in h.similar]}


@app.post("/api/prepare")
def prepare(req: PrepareRequest) -> dict:
    try:
        validate_settings()
    except EnvironmentError as e:
        raise HTTPException(500, str(e))
    selected = _select(req)
    memory = not settings.has_db
    label = f"{selected.query} ({selected.sense.name})"
    job_id = uuid.uuid4().hex
    job = Job(label=label)
    job.logs.append(f"[0단계] 선택한 의미 → {selected.sense.name}: {selected.sense.definition}")
    if memory:
        job.logs.append("FIRESTORE_PROJECT가 없어 DB 없이(메모리 버전으로) 실행합니다.")
    _sweep()
    with _lock:
        _jobs[job_id] = job
    threading.Thread(target=_run_job, args=(job_id, selected, req, memory), daemon=True).start()
    return {"job_id": job_id, "label": label}


@app.post("/api/leave")
def leave(req: LeaveRequest) -> dict:
    """페이지를 떠나거나 검색을 바꾸면 해당 작업과 대화 기록을 메모리에서 지운다."""
    _forget(req.job_id, req.session_id)
    return {"ok": True}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "작업을 찾을 수 없습니다 (오래 쓰지 않았거나 서버가 다시 켜졌습니다. 처음부터 다시 해 주세요).")
    job.last_seen = time.time()
    return {"status": job.status, "logs": job.logs, "session_id": job.session_id,
            "error": job.error, "label": job.label, "images": job.images,
            "hot": job.hot, "hot_articles": job.hot_articles, "elapsed": round(job.elapsed, 1),
            "db_articles": job.db_articles, "basis": job.basis.payload() if job.basis else None,
            "db_collected": _day(job.basis.db_collected_at) if job.basis and job.basis.db_collected_at else ""}


# 질문과 답변

def _get_session(session_id: str) -> Session:
    session = _sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "세션이 없습니다 (오래 쓰지 않았거나 서버가 다시 켜졌습니다. 뉴스를 다시 준비해 주세요).")
    return session


@app.post("/api/ask")
def ask(req: AskRequest) -> dict:
    """완성된 답변을 반환한다. 기존 기사에 근거가 없으면 wait로 재질문을 요청한다."""
    session = _get_session(req.session_id)
    basis = _basis_payload(session)
    question = req.question.strip()
    try:
        answer = session.ask(question, None)
    except NotInDbYet:
        return {"question": question, "wait": True, "message": WAIT_MESSAGE, "basis": basis}
    return _answer_payload(answer, basis)


WAIT_MESSAGE = "DB에 저장된 기사에는 답할 내용이 없어서, 새 기사를 모아 저장한 뒤에 답합니다."


def _basis_payload(session: Session) -> Optional[dict]:
    """답변 도중 준비가 끝나더라도 안내 문구는 질문을 받은 시점의 기준을 유지한다."""
    return session.basis.payload() if session.basis else None


@app.post("/api/ask/stream")
def ask_stream(req: AskRequest) -> StreamingResponse:
    """한 줄에 JSON 이벤트 하나를 보낸다. basis는 답변 기준, token은 답변 조각이다.
    마지막 이벤트는 done(답변과 출처), wait(새 기사 반영 후 재질문), error 중 하나다."""
    session = _get_session(req.session_id)
    basis = _basis_payload(session)
    question = req.question.strip()
    events: queue.Queue = queue.Queue()
    if basis:
        events.put({"type": "basis", **basis})

    def work() -> None:
        try:
            answer = session.ask(question, lambda text: events.put({"type": "token", "text": text}))
            events.put({"type": "done", **_answer_payload(answer, basis)})
        except NotInDbYet:
            events.put({"type": "wait", "message": WAIT_MESSAGE})
        except Exception as e:
            traceback.print_exc()
            events.put({"type": "error", "message": str(e) or type(e).__name__})

    def lines() -> Iterator[str]:
        while True:
            event = events.get()
            yield json.dumps(event, ensure_ascii=False) + "\n"
            if event["type"] not in ("basis", "token"):
                return

    threading.Thread(target=work, daemon=True).start()
    return StreamingResponse(lines(), media_type="application/x-ndjson")


def _answer_payload(answer: Answer, basis: Optional[dict] = None) -> dict:
    """답변 속 기사 번호를 그대로 쓴다. 인용 번호가 없으면 전체 출처를 반환한다."""
    shown = answer.cited or list(range(1, len(answer.sources) + 1))
    sources = []
    for i in shown:
        if not 1 <= i <= len(answer.sources):
            continue
        src = answer.sources[i - 1]
        sources.append({
            "n": i, "title": src.title, "press": src.press or "알 수 없음", "link": src.link,
            "pub_date": src.pub_date.strftime("%Y-%m-%d") if src.pub_date else "",
            "kind": answer.source_kinds[i - 1] if i <= len(answer.source_kinds) else "",
        })
    return {
        "question": answer.question,
        "answer": answer.answer,
        "sources": sources,
        "unused": len(answer.sources) - len(sources),
        "basis": basis,
    }


def main() -> None:
    import uvicorn

    p = argparse.ArgumentParser(prog="python web.py", description="QuPicT 웹 서비스")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    args = p.parse_args()
    print(f"브라우저에서 http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port} 을 여세요.")
    from qupict.prepare import collect, filtering
    from qupict.core import db
    db.warm_up()
    collect.warm_up_parser()
    filtering.warm_up_kiwi()
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()