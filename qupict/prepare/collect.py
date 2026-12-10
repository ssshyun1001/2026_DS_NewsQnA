"""
[1단계] 선택한 의미에 맞춰 네이버 뉴스를 검색하고 기사 본문·언론사·이미지 정보를 수집한다.

한 검색어의 결과로 수집 한도가 차지 않도록 검색어별 결과를 번갈아 뽑는다.
수집 기간은 검색 결과의 발행일을 기준으로 적용한다. DB에 이미 있는 기사는 새 수집 대상에 연결해 재사용한다.
"""
from __future__ import annotations

import asyncio
import os
import re
import ssl
import warnings
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import aiohttp
from bs4 import BeautifulSoup, Tag, UnicodeDammit
from tenacity import retry, stop_after_attempt, wait_exponential

from qupict.utils import timing
from qupict.utils.concurrency import timed_call
from qupict.core.config import settings
from qupict.core.schemas import Article, ArticleImage, NewsMeta, SelectedSense, unique_terms

_NAVER_NEWS_URL = "https://naverapihub.apigw.ntruss.com/search/v1/news"
_TAG_RE = re.compile(r"<.*?>")

_NAVER_MAX_DISPLAY = 100        # 네이버 뉴스 검색 API가 한 번에 주는 최대 건수
DEFAULT_MAX_ARTICLES = 100      # 대상 하나당 수집할 기사 수 상한 (질문 서비스 기본값)
SEARCH_PAGES = 3                # 검색어 하나당 최대 몇 쪽(1쪽 = 100건)까지 받을지. 기간 밖으로 나가면 일찍 멈춘다
RELEVANCE_PAGES = 1             # 관련도순으로 받을 쪽수 (검색어당 상위 100건). 뒤쪽으로 갈수록 관련성이 떨어지고,
                                #   관련도순은 일찍 멈출 수 없어 쪽수만큼 호출이 늘어난다

SEARCH_TIMEOUT_SECONDS = 10
MAX_RELATED_IN_QUERY = 8       # "검색어 + 연관어" 조합에 쓸 연관어 개수 (= 연관어 최대 개수, API 호출 수 = 이 값 + 별칭 수)


# ---------------------------------------------------------------------------
# 검색
# ---------------------------------------------------------------------------

def _strip_html(text: str) -> str:
    return _TAG_RE.sub("", text).replace("&quot;", '"').replace("&amp;", "&")


def _parse_pubdate(raw: str) -> datetime | None:
    # 예: 'Mon, 01 Jan 2024 12:00:00 +0900'
    try:
        return datetime.strptime(raw, "%a, %d %b %Y %H:%M:%S %z")
    except (ValueError, TypeError):
        return None


def build_search_terms(selected: SelectedSense) -> list[str]:
    """고른 의미로 네이버 검색어 목록을 만든다: 검색어 + 연관어, 별칭. (검색어 단독은 좁힐 단어가 없을 때만)"""
    query = selected.query
    combos = [f"{query} {t}" for t in selected.sense.related_terms[:MAX_RELATED_IN_QUERY]]
    if selected.sense.is_custom and selected.sense.aliases:
        # 직접 입력은 사용자 설명이 기준이다. 여러 대상을 묶은 설명이면 각 이름(별칭)으로 검색하고, "검색어 + 연관어"는 하나만 섞는다
        return unique_terms([*selected.sense.aliases, *combos[:1]]) or [query]
    return unique_terms([*combos, *selected.sense.aliases]) or [query]


def _interleave(results_by_term: list[list[NewsMeta]], limit: int) -> list[NewsMeta]:
    """검색어별 결과를 돌아가며 하나씩 뽑아 합친다. 같은 기사(링크)는 한 번만 넣는다.

    예: A=[a1,a2,a3], B=[b1,b2] → a1, b1, a2, b2, a3
    """
    merged: list[NewsMeta] = []
    seen: set[str] = set()
    for i in range(max((len(r) for r in results_by_term), default=0)):
        for results in results_by_term:
            if len(merged) >= limit:
                return merged
            if i < len(results) and results[i].link not in seen:
                seen.add(results[i].link)
                merged.append(results[i])
    return merged


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=1, max=8))
async def _fetch_page(session: aiohttp.ClientSession, keyword: str, start: int, sort: str = "date") -> list[dict]:
    """네이버 뉴스 검색 한 쪽. sort: "date"(최신순) 또는 "sim"(관련도순)."""
    headers = {
        "X-NCP-APIGW-API-KEY-ID": settings.naver_client_id,
        "X-NCP-APIGW-API-KEY": settings.naver_client_secret,
    }
    params = {"query": keyword, "display": _NAVER_MAX_DISPLAY, "start": start, "sort": sort}
    async with session.get(_NAVER_NEWS_URL, headers=headers, params=params) as resp:
        resp.raise_for_status()
        data = await resp.json(content_type=None)
        return data.get("items", [])


async def _fetch_one_keyword(session: aiohttp.ClientSession, keyword: str,
                             cutoff: datetime | None = None, pages: int = None,
                             sort: str = "date") -> list[dict]:
    """검색어 하나를 최대 pages쪽(1쪽 = 100건)까지 받는다. sort: "date"(최신순) 또는 "sim"(관련도순)."""
    pages = SEARCH_PAGES if pages is None else pages
    items: list[dict] = []
    for page in range(pages):
        batch = await _fetch_page(session, keyword, 1 + page * _NAVER_MAX_DISPLAY, sort)
        items.extend(batch)
        if len(batch) < _NAVER_MAX_DISPLAY:
            break
        last = _parse_pubdate(batch[-1].get("pubDate", ""))
        if sort == "date" and cutoff and last and last < cutoff:
            break
    return items


def _to_metas(items: list[dict], search_term: str, cutoff: datetime) -> list[NewsMeta]:
    metas = []
    for item in items:
        original = item.get("originallink") or item.get("link")
        if not original:
            continue
        pub_date = _parse_pubdate(item.get("pubDate", ""))
        if pub_date and pub_date < cutoff:
            continue
        naver = item.get("link") or ""
        metas.append(NewsMeta(
            title=_strip_html(item.get("title", "")),
            link=original,
            naver_link=naver if "news.naver.com" in naver else None,
            pub_date=pub_date,
            description=_strip_html(item.get("description", "")),
            search_term=search_term,
        ))
    return metas


async def search_news(
    selected: SelectedSense,
    period_days: int,
    max_articles: int = DEFAULT_MAX_ARTICLES,
) -> list[NewsMeta]:
    """고른 의미로 검색어들을 만들어 동시에 검색하고, 기간 안의 기사를 최대 max_articles건 돌려준다.
    고르는 순서: 1순위 관련성, 2순위 최신성
    """
    terms = build_search_terms(selected)
    cutoff = datetime.now(timezone.utc) - timedelta(days=period_days)

    # 1) 검색어마다 관련도순 상위 결과를 관련 후보로 삼는다(관련 없는 기사가 걸러진다)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=SEARCH_TIMEOUT_SECONDS)) as session:
        # 검색어마다 관련도순 · 최신순 두 가지를 모두, 전부 동시에 받는다 (API 호출은 무료)
        responses = await asyncio.gather(
            *(_fetch_one_keyword(session, t, cutoff, pages=RELEVANCE_PAGES, sort="sim") for t in terms),
            *(_fetch_one_keyword(session, t, cutoff) for t in terms),
            return_exceptions=True,
        )

    by_relevance, by_date = [], []
    # 2) 관련 후보 안에서 최신 기사부터, 검색어별로 돌아가며 뽑아 상한을 채운다.
    for kind, results, part in (("관련도순", by_relevance, responses[:len(terms)]),
                                ("최신순", by_date, responses[len(terms):])):
        for term, items in zip(terms, part):
            if isinstance(items, Exception):  # 검색 하나가 실패해도 나머지는 쓴다
                print(f"  [검색 실패] '{term}' ({kind}): {type(items).__name__}")
                continue
            results.append(_to_metas(items, term, cutoff))

    # 관련 후보 안에서는 최신 기사부터 (게시일을 모르는 기사는 맨 뒤). 같은 날짜면 관련도순 순서가 유지된다
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    by_relevance = [sorted(results, key=lambda m: m.pub_date or oldest, reverse=True) for results in by_relevance]

    # 3) 관련도순 결과는 기간으로 거르면 모자랄 수 있어서, 모자란 만큼 최신순 결과(기간 안)로 채운다.
    picked = _interleave(by_relevance, max_articles)
    if len(picked) < max_articles:
        seen = {m.link for m in picked}
        rest = [[m for m in results if m.link not in seen] for results in by_date]
        picked += _interleave(rest, max_articles - len(picked))
    return picked


# ---------------------------------------------------------------------------
# 본문·언론사·이미지 크롤링
#
# 네이버 뉴스 주소(n.news.naver.com)가 있으면 거기서 먼저 가져온다. 언론사마다 HTML이 다른
# 원문 사이트보다 구조가 일정해서 본문·사진 설명·언론사 이름을 안정적으로 찾을 수 있다.
# 실패하면 언론사 원문 주소로 다시 시도한다.
# ---------------------------------------------------------------------------

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
}

# 본문 영역을 찾는 셀렉터 (위에서부터 순서대로 시도, 필요하면 언론사별로 추가)
_SELECTOR_CANDIDATES = [
    "#dic_area",          # 네이버 뉴스 (일반)
    "#newsct_article",
    "div.article_body",
    "div#articleBodyContents",
    "div.news_end",
    "[itemprop='articleBody']",       # 표준 표기 (여러 언론사)
    "#article-view-content-div",       # 국내 지역·전문지에서 많이 쓰는 기사 관리 시스템
    "#articleBody",
    "#article_body",
    "div.article_view",
    "#news_body_area",                 # 프라임경제
    "div.newsview div.content",        # bnt뉴스 (<p> 없이 div 안에 바로 본문이 있다)
    "article",                      # 마지막 수단 (사이드바 기사 목록까지 잡힐 수 있음)
]

_MIN_CONTENT_LENGTH = 100
_MAX_CONTENT_LENGTH = 6000       # 과도한 컨텍스트 방지
MAX_IMAGES_PER_ARTICLE = 5
# 아이콘·로고·기자 프로필 사진 등 기사 내용과 상관없는 이미지 주소
_SKIP_IMAGE_RE = re.compile(r"(icon|logo|btn|banner|blank|spacer|avatar|profile|default-user|byline|\.gif($|\?))", re.I)


def _find_body(soup: BeautifulSoup) -> Tag | None:
    for selector in _SELECTOR_CANDIDATES:
        node = soup.select_one(selector)
        if node and len(node.get_text(strip=True)) >= _MIN_CONTENT_LENGTH:
            return node
    return None


def _image_caption(img: Tag) -> str:
    """사진 설명 찾기: <figure>의 <figcaption> → 네이버 뉴스의 em.img_desc → alt 순서."""
    figure = img.find_parent("figure")
    if figure and figure.find("figcaption"):
        return figure.find("figcaption").get_text(" ", strip=True)
    wrapper = img.find_parent(class_="end_photo_org")
    desc = wrapper.find(class_="img_desc") if wrapper else img.find_next_sibling(class_="img_desc")
    if desc:
        return desc.get_text(" ", strip=True)
    return (img.get("alt") or "").strip()


def _extract_images(body: Tag) -> list[ArticleImage]:
    images: list[ArticleImage] = []
    seen: set[str] = set()
    for img in body.find_all("img"):
        url = img.get("data-src") or img.get("src") or ""  # 네이버는 지연 로딩이라 data-src에 실제 주소가 있다
        if not url.startswith("http") or url in seen or _SKIP_IMAGE_RE.search(url):
            continue
        seen.add(url)
        images.append(ArticleImage(url=url, caption=_image_caption(img)))
        if len(images) >= MAX_IMAGES_PER_ARTICLE:
            break
    return images


_MAX_PRESS_NAME = 20


def _meta_content(soup: BeautifulSoup, prop: str) -> str:
    tag = soup.find("meta", attrs={"property": prop})
    return (tag.get("content") or "").strip() if tag else ""


def _extract_press(soup: BeautifulSoup) -> str | None:
    """언론사 이름 찾기."""
    logo = soup.select_one(".media_end_head_top_logo img[alt]")
    # 네이버 뉴스 상단 로고의 alt로 언론사 이름 찾기
    if logo and logo.get("alt", "").strip():
        return logo["alt"].strip()
    # 네이버 뉴스의 og:article:author "언론사 | 네이버"로 언론사 이름 찾기
    author = _meta_content(soup, "og:article:author")
    # '|'가 들어 있는 네이버 형식이면
    if "|" in author:
        return author.split("|")[0].strip() or None
    # 언론사 사이트의 og:site_name으로 언론사 이름 찾기
    site = _meta_content(soup, "og:site_name")
    if len(site) > _MAX_PRESS_NAME:
        # 사이트 이름 자리에 페이지 제목을 넣는 언론사가 있다 → "제목 - 슬로건 - 뉴스엔"의 마지막 부분만 쓴다
        last = site.rsplit(" - ", 1)[-1].strip()
        site = last if len(last) <= _MAX_PRESS_NAME else ""
    if site and site not in ("네이버 뉴스", "NAVER"):
        return site
    return None


def parse_article_html(html: str) -> tuple[str, list[ArticleImage], str | None]:
    """기사 HTML → (본문, 이미지 목록, 언론사)."""
    soup = BeautifulSoup(html, "lxml")
    press = _extract_press(soup)
    body = _find_body(soup)
    if body is None:  # 본문 영역을 못 찾으면 <p> 태그를 모두 모아 본다 (이미지는 포기)
        text = " ".join(p.get_text(strip=True) for p in soup.find_all("p"))
        return text, [], press
    images = _extract_images(body)
    for caption in body.select(".img_desc, figcaption"):  # 사진 설명은 본문 텍스트에서 뺀다
        caption.decompose()
    return body.get_text(separator=" ", strip=True), images, press


def _decode_html(raw: bytes, header_charset: str | None) -> str:
    """페이지 문자셋에 맞게 글자로 바꾼다."""
    if header_charset:
        try:
            return raw.decode(header_charset)
        except (UnicodeDecodeError, LookupError):
            pass
    dammit = UnicodeDammit(raw, ["utf-8", "cp949", "euc-kr"], is_html=True)
    return dammit.unicode_markup or raw.decode("utf-8", errors="replace")


#   이미지 내려받기(download_images)는 파일이 커서 CRAWL_TIMEOUT_SECONDS를 그대로 쓴다.
CRAWL_PAGE_TIMEOUT_SECONDS = 5

_lenient_ssl: ssl.SSLContext | None = None


def _lenient_ssl_context() -> ssl.SSLContext:
    """인증서 검사를 하지 않고 오래된 암호화 방식도 받는 연결 설정. 정상 보안 연결이 실패한 사이트에만 쓴다."""
    global _lenient_ssl
    if _lenient_ssl is None:
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.set_ciphers("DEFAULT:@SECLEVEL=0")                 # 오래된 암호화 방식 허용
        context.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)
        with warnings.catch_warnings():                             # TLS 1.0은 "오래됨" 경고가 뜬다
            warnings.simplefilter("ignore", DeprecationWarning)
            context.minimum_version = ssl.TLSVersion.TLSv1
        _lenient_ssl = context
    return _lenient_ssl


async def _get_html(session: aiohttp.ClientSession, url: str) -> str | None:
    """기사 페이지를 받는다. 보안 연결(SSL) 문제로 실패하면 느슨한 설정으로 한 번 더 받는다."""
    timeout = aiohttp.ClientTimeout(total=min(settings.crawl_timeout_seconds, CRAWL_PAGE_TIMEOUT_SECONDS))
    for lenient in (False, True):
        options = {"ssl": _lenient_ssl_context()} if lenient else {}
        try:
            async with session.get(url, headers=_HEADERS, timeout=timeout, **options) as resp:
                if resp.status != 200:
                    return None
                return _decode_html(await resp.read(), resp.charset)
        except aiohttp.ClientSSLError:          # 인증서 검증 실패 · 연결 협상 실패 → 느슨한 설정으로 다시
            continue
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None
    return None


# ---------------------------------------------------------------------------
# 기사 HTML은 여러 프로세스에 나눠 파싱한다. 프로세스 풀을 쓸 수 없으면 현재 프로세스에서 처리한다.
# Windows에서는 자식 프로세스가 실행 파일을 다시 불러오므로 크롤링 시작 코드는 if __name__ == "__main__": 안에 둔다.
# ---------------------------------------------------------------------------

PARSE_PROCESSES = min(8, os.cpu_count() or 1)   # 0 또는 1이면 프로세스를 쓰지 않는다
_parse_pool: ProcessPoolExecutor | None = None


def _get_parse_pool() -> ProcessPoolExecutor | None:
    global _parse_pool
    if _parse_pool is None and PARSE_PROCESSES > 1:
        _parse_pool = ProcessPoolExecutor(max_workers=PARSE_PROCESSES)
    return _parse_pool


_parse_pool_warmed = False


def warm_up_parser() -> None:
    """해석용 프로세스를 미리 띄운다 (시작에 약 1초). 검색하는 동안 불러 두면 기다림이 겹친다.
    여러 번 불러도 한 번만 띄운다."""
    global _parse_pool_warmed
    pool = _get_parse_pool()
    if pool is None or _parse_pool_warmed:
        return
    _parse_pool_warmed = True
    try:
        for _ in range(PARSE_PROCESSES):
            pool.submit(parse_article_html, "")
    except (BrokenProcessPool, RuntimeError):
        _disable_parse_pool()


def _disable_parse_pool() -> None:
    global _parse_pool, PARSE_PROCESSES
    PARSE_PROCESSES = 0
    if _parse_pool is not None:
        _parse_pool.shutdown(wait=False, cancel_futures=True)
    _parse_pool = None


async def _parse_html(html: str) -> tuple[str, list[ArticleImage], str | None]:
    pool = _get_parse_pool()
    if pool is not None:
        try:
            return await asyncio.get_running_loop().run_in_executor(pool, parse_article_html, html)
        except (BrokenProcessPool, RuntimeError):
            _disable_parse_pool()       # 프로세스를 못 쓰면 이후로는 이 프로세스에서 해석한다
    return parse_article_html(html)


async def _fetch_and_parse(
    session: aiohttp.ClientSession, meta: NewsMeta, semaphore: asyncio.Semaphore
) -> Article | None:
    urls = [u for u in (meta.naver_link, meta.link) if u]
    for url in urls:
        async with semaphore:                   # 동시 다운로드 수만 제한한다 (해석하는 동안에는 자리를 비켜 준다)
            html = await _get_html(session, url)
        if not html:
            continue
        content, images, press = await _parse_html(html)
        if len(content) >= _MIN_CONTENT_LENGTH:
            return Article(
                title=meta.title,
                link=meta.link,
                press=press or meta.press,
                pub_date=meta.pub_date,
                content=content[:_MAX_CONTENT_LENGTH],
                description=meta.description,
                search_term=meta.search_term,
                images=images,
                collected_at=datetime.now(timezone.utc),
            )
    return None


# 동시에 내려받는 기사 수. 처음 접속하는 사이트는 몇 초씩 걸리기도 해서, 적으면 느린 다운로드가 자리를 막는다.
CRAWL_CONCURRENCY = 64
CRAWL_PER_HOST = 8          # 한 사이트에 동시에 여는 연결 수


async def crawl_articles(metas: list[NewsMeta], concurrency: int = CRAWL_CONCURRENCY) -> list[Article]:
    """기사 정보 목록을 받아 병렬로 본문을 가져온다. 본문을 못 가져온 기사는 빠진다 (결과는 metas 순서)."""
    warm_up_parser()
    semaphore = asyncio.Semaphore(concurrency)
    connector = aiohttp.TCPConnector(limit_per_host=CRAWL_PER_HOST)
    async with aiohttp.ClientSession(connector=connector) as session:
        results = await asyncio.gather(*(_fetch_and_parse(session, m, semaphore) for m in metas))
    return [a for a in results if a is not None]


# ---------------------------------------------------------------------------
# 이미지 파일 내려받기
# ---------------------------------------------------------------------------

MAX_IMAGE_BYTES = 5 * 1024 * 1024   # 5MB보다 큰 파일은 받지 않는다 (DB 용량·LLM 입력 한도)
MIN_IMAGE_BYTES = 5 * 1024


async def _download_one(
    session: aiohttp.ClientSession, image: ArticleImage, referer: str, semaphore: asyncio.Semaphore
) -> bool:
    if image.data is not None:          # 이미 받은 이미지는 건너뛴다
        return True
    # 일부 사이트는 다른 사이트에서 이미지를 직접 가져가는 것을 막아서, 기사 주소를 Referer로 같이 보낸다
    headers = {**_HEADERS, "Referer": referer}
    async with semaphore:
        try:
            timeout = aiohttp.ClientTimeout(total=settings.crawl_timeout_seconds)
            async with session.get(image.url, headers=headers, timeout=timeout) as resp:
                content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
                if resp.status != 200 or not content_type.startswith("image/"):
                    return False
                if resp.content_length and resp.content_length > MAX_IMAGE_BYTES:
                    return False
                # 끝까지 조각조각 읽는다. resp.content.read(n)은 "n바이트까지 전부"가 아니라
                # "지금 도착해 있는 만큼(n 이하)"만 돌려줘서 큰 이미지가 중간에 잘린다.
                parts, size = [], 0
                async for part in resp.content.iter_chunked(64 * 1024):
                    size += len(part)
                    if size > MAX_IMAGE_BYTES:
                        return False
                    parts.append(part)
                data = b"".join(parts)
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return False
    if not data or not (MIN_IMAGE_BYTES <= len(data) <= MAX_IMAGE_BYTES):
        return False
    image.data, image.content_type = data, content_type
    return True


async def download_images(articles: list[Article], concurrency: int = 8) -> tuple[int, int]:
    """기사들의 이미지 파일을 내려받아 ArticleImage.data에 채운다.

    받지 못한 이미지(주소 오류, 이미지가 아님, 5KB 미만·5MB 초과)는 data가 None으로 남는다.
    돌려주는 값: (받은 개수, 전체 이미지 개수)
    """
    semaphore = asyncio.Semaphore(concurrency)
    jobs = [(img, a.link) for a in articles for img in a.images]
    async with aiohttp.ClientSession() as session:
        results = await asyncio.gather(*(_download_one(session, img, ref, semaphore) for img, ref in jobs))
    return sum(results), len(jobs)


async def collect_articles(
    selected: SelectedSense,
    period_days: int,
    max_articles: int = DEFAULT_MAX_ARTICLES,
) -> tuple[list[NewsMeta], list[Article]]:
    """검색 + 크롤링을 한 번에. 검색 결과(metas)도 같이 돌려준다 (실험의 Baseline = API 결과 그대로)."""
    metas = await search_news(selected, period_days, max_articles)
    articles = await crawl_articles(metas)
    return metas, articles


@dataclass
class CollectResult:
    """collect_to_db 결과. topic_id로 이후 단계가 DB에서 기사를 꺼내 쓴다."""
    topic_id: int
    searched: int        # 네이버 검색으로 찾은 기사 수 (기간 안, 중복 링크 제외)
    reused: int          # DB에 이미 있어서 크롤링 없이 topic에 연결만 한 기사 수
    crawled: int         # 새로 크롤링해 저장한 기사 수
    crawl_failed: int    # 본문을 못 가져와서 저장하지 못한 기사 수 (다음 수집 때 다시 시도한다)
    images: int          # 새로 저장한 기사의 이미지 수 (주소·캡션)

    def summary(self) -> str:
        return (f"검색 {self.searched}건 → DB 재사용 {self.reused}건 + 새로 저장 {self.crawled}건"
                f" (본문 실패 {self.crawl_failed}건, 이미지 {self.images}개)")


async def collect_to_db(
    selected: SelectedSense,
    period_days: int,
    max_articles: int = DEFAULT_MAX_ARTICLES,
) -> CollectResult:
    """선택한 의미로 수집 대상을 만들거나 기존 대상을 재사용한다.
    지정한 간의 뉴스는 매번 다시 검색한다. DB에 있는 기사는 대상에 연결하고, 새 기사만 크롤링해 저장한다.
    """
    from qupict.core import db

    warm_up_parser()        # 해석용 프로세스는 검색하는 동안 미리 띄운다
    # topic 저장(DB)과 네이버 검색은 서로 상관없어서 동시에 한다
    with timing.timed("topic 저장(DB) + 검색(네이버 API), 동시") as t:
        (topic_id, topic_sec), metas = await asyncio.gather(
            asyncio.to_thread(timed_call, db.save_topic, selected),
            search_news(selected, period_days, max_articles),
        )
        t.note = (f"topic 저장 {topic_sec:.2f}초, 검색어 {len(build_search_terms(selected))}개 → "
                  f"기사 {len(metas)}건")
    with timing.timed("이미 있는 기사 연결(DB)") as t:
        new_metas = db.link_known_articles(topic_id, metas)
        t.note = f"재사용 {len(metas) - len(new_metas)}건"
    with timing.timed("본문 크롤링") as t:
        articles = await crawl_articles(new_metas)
        t.note = f"성공 {len(articles)} / 시도 {len(new_metas)}건"
    with timing.timed("기사 저장(DB)") as t:
        db.save_articles(topic_id, articles)
        db.mark_topic_collected(topic_id)
        t.note = f"{len(articles)}건"
    return CollectResult(
        topic_id=topic_id,
        searched=len(metas),
        reused=len(metas) - len(new_metas),
        crawled=len(articles),
        crawl_failed=len(new_metas) - len(articles),
        images=sum(len(a.images) for a in articles),
    )
