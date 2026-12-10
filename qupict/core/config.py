"""
전역 설정. .env 파일에서 API 키 및 튜닝 파라미터를 로드한다.
"""
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()


def _get_float(name: str, default: float) -> float:
    val = os.getenv(name)
    return float(val) if val else default


def _get_int(name: str, default: int) -> int:
    val = os.getenv(name)
    return int(val) if val else default


@dataclass(frozen=True)
class Settings:
    # OpenAI
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    # 비워 두면 OpenAI 공식 API, 학교 팩트챗을 쓰면 https://factchat-cloud.mindlogic.ai/v1/gateway
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "")
    chat_model: str = os.getenv("OPENAI_CHAT_MODEL", "gpt-4o-mini")
    embedding_model: str = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")

    # Naver Search API
    naver_client_id: str = os.getenv("NAVER_CLIENT_ID", "")
    naver_client_secret: str = os.getenv("NAVER_CLIENT_SECRET", "")

    # 서비스 DB = Google Cloud Firestore (프로젝트 id). 비어 있으면 DB 없이(메모리 버전으로) 돈다.
    #   인증: Cloud Run은 서비스 계정이 자동으로, 로컬은 GOOGLE_APPLICATION_CREDENTIALS = 서비스 계정 키 파일 경로
    firestore_project: str = os.getenv("FIRESTORE_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT", "")
    firestore_database: str = os.getenv("FIRESTORE_DATABASE", "(default)")   # 무료 한도는 (default) DB에만 있다

    # Pipeline tuning
    # 중복 제거 기준 (쉼표로 여러 개): "title"(제목 임베딩) | "content"(검색어가 들어간 문단 임베딩)
    #   | "noun"(제목의 드문 고유명사 겹침, TF-IDF) | "jaccard"(제목+검색어 문단 글자 3-gram 자카드)
    #   "both" = title,content / "all" = 넷 다 (기본값)
    dedup_by: str = os.getenv("DEDUP_BY", "all")
    # 기준별 코사인 유사도 임계값 (이 값 이상이면 그 기준에서 '비슷함')
    dedup_title_threshold: float = _get_float("DEDUP_TITLE_THRESHOLD", 0.7)
    # 옛 환경변수 이름 DEDUP_SIMILARITY_THRESHOLD도 읽는다
    dedup_content_threshold: float = _get_float("DEDUP_CONTENT_THRESHOLD",
                                                _get_float("DEDUP_SIMILARITY_THRESHOLD", 0.7))
    # 제목 고유명사 TF-IDF 코사인 유사도 임계값
    dedup_noun_threshold: float = _get_float("DEDUP_NOUN_THRESHOLD", 0.3)
    # 제목+검색어 문단 글자 3-gram 자카드 유사도 임계값 (DEDUP_BY에 jaccard를 넣었을 때)
    dedup_jaccard_threshold: float = _get_float("DEDUP_JACCARD_THRESHOLD", 0.5)
    # content 기준: 검색어·별칭이 든 문장의 앞뒤 몇 문장까지 문단으로 볼지
    dedup_passage_window: int = _get_int("DEDUP_PASSAGE_WINDOW", 2)
    # content 기준에서 본문에 검색어가 없을 때 대신 비교할 본문 앞 문장 수 (jaccard 기준도 같음)
    dedup_lead_sentences: int = _get_int("DEDUP_LEAD_SENTENCES", 5)
    # 기준이 여러 개일 때 묶는 방법: "and"(모두 임계값 이상) | "or"(하나라도 이상) | 숫자 k(k개 이상)
    dedup_rule: str = os.getenv("DEDUP_RULE", "2")

    top_k_articles: int = _get_int("TOP_K_ARTICLES", 10)
    max_crawl_articles: int = _get_int("MAX_CRAWL_ARTICLES", 150)
    crawl_timeout_seconds: int = _get_int("CRAWL_TIMEOUT_SECONDS", 10)
    # LLM · 임베딩 요청 하나를 기다리는 최대 시간(초). 넘으면 끊고 다시 보낸다 (최대 2번 더, qupict/core/llm.py).
    #   정상 응답은 가장 길어도 약 5초라 15초로 둔다. 타임아웃 오류가 자주 보이면 .env에서 올린다.
    #   답변은 스트리밍이라 제한 시간이 "다음 글자가 올 때까지"에 적용되어 긴 답변도 끊기지 않는다.
    llm_timeout_seconds: float = _get_float("LLM_TIMEOUT_SECONDS", 15)
    embed_timeout_seconds: float = _get_float("EMBED_TIMEOUT_SECONDS", 15)
    # 질문-청크(기사) 간 코사인 유사도가 이 값 미만이면 답변 근거로 쓰지 않는다.
    # 0.5: 확실히 관련된 근거만 쓰도록 엄격하게. 관련 청크는 보통 0.48~0.70이라 상위 일부만 남는다.
    #   근거가 하나도 안 남으면 답변은 "관련 뉴스를 찾지 못했습니다"로 끝난다.
    relevance_similarity_threshold: float = _get_float("RELEVANCE_SIMILARITY_THRESHOLD", 0.50)
    # 서비스(run.py · web.py)에서 기사 이미지를 글로 바꾸는 방법. 기본: "ocr"
    #   "ocr" = 이미지 속 글자 읽기 (LLM 비용 0, "준비 완료" 뒤 백그라운드에서 → 준비 시간에 영향 없음). 엔진은 OCR_ENGINE
    #   "vlm" = LLM이 이미지 설명 (준비 시간에 포함되어 기사 100건 기준 1분 정도 늘어난다)
    #   "off" = 새로 만들지 않음. 어느 쪽이든 이미 만들어 둔 이미지 글은 청크에 그대로 들어간다.
    #   옛 설정 DESCRIBE_IMAGES=1은 "vlm"으로 읽는다. (admin.py index-all은 이 설정과 상관없이 --no-images로 정한다)
    image_text: str = (os.getenv("IMAGE_TEXT")
                       or ("vlm" if os.getenv("DESCRIBE_IMAGES") == "1" else "ocr")).strip().lower()
    # IMAGE_TEXT=ocr일 때 글자를 읽는 엔진 (qupict/prepare/ocr.py). 기본: "easyocr"
    #   "easyocr" = 이 PC에서 직접 (비용 0, CPU만이면 느리고 메모리 약 1.7GB → 배포 서버에는 맞지 않음)
    #   "vision"  = Google Cloud Vision API (서버 부담 거의 없음, 월 1,000장 무료 뒤 유료. GCP에서 API를 켜야 함)
    ocr_engine: str = os.getenv("OCR_ENGINE", "easyocr").strip().lower()

    @property
    def has_db(self) -> bool:
        """서비스 DB(Firestore)를 쓸 수 있게 설정되어 있는지."""
        return bool(self.firestore_project)


settings = Settings()


def validate_settings() -> None:
    missing = []
    if not settings.openai_api_key:
        missing.append("OPENAI_API_KEY")
    if not settings.naver_client_id:
        missing.append("NAVER_CLIENT_ID")
    if not settings.naver_client_secret:
        missing.append("NAVER_CLIENT_SECRET")
    if missing:
        raise EnvironmentError(
            f"다음 환경변수가 설정되지 않았습니다: {', '.join(missing)}. "
            f".env 파일을 확인하세요 (.env.example 참고)."
        )
