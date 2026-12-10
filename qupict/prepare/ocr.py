"""
기사 이미지 속 글자 읽기 (OCR): VLM 대신 쓰는 이미지 → 글자 변환

  read_image_text(data)    이미지 파일(bytes) → 이미지 속 글자
                           (글자가 없거나 너무 짧으면 "", Vision API 요청이 실패하면 None → 다음 실행 때 다시 읽음)
  ocr_text_chunk(...)      이미지 청크에 넣을 글
  is_available()           고른 OCR 엔진의 라이브러리가 설치되어 있는지
  model_name()             DB(기사 문서 images.{이미지}.described_model)에 남길 이름
  concurrency()            동시에 읽을 이미지 수

OCR 엔진 (OCR_ENGINE, qupict/core/config.py)
  - "easyocr" (기본): 이 PC에서 직접 읽는다. 비용 0. GPU(CUDA)가 있으면 1장 0.2~0.5초,
    CPU만이면 1장 7~28초(12-07 측정)이고 메모리를 약 1.7GB 쓴다 → 배포 서버(2GiB · CPU 1개)에는 맞지 않음.
    모델(한국어 + 영어, 약 100MB)은 처음 쓸 때 ~/.EasyOCR 폴더에 한 번 내려받는다.
  - "vision": Google Cloud Vision API(글자 인식)로 읽는다. 서버 메모리 · CPU를 거의 안 쓰고 여러 장을 동시에 보낸다.
    월 1,000장 무료, 그 뒤 유료. 인증은 Firestore와 같다 (Cloud Run은 서비스 계정, 로컬은 gcloud 로그인).
    GCP 콘솔에서 Cloud Vision API를 켜 두어야 한다.

VLM과 다른 점
  - 장면을 설명하지 않는다 (인물·현장 사진은 글자가 없어서 결과 없음).
  - 대신 인포그래픽·표·그래프·자막의 숫자와 문구를 그대로 읽는다. LLM 비용이 없다.

서비스는 "준비 완료" 뒤 백그라운드에서 돌린다 (indexing.index_topic(ocr_images=True), run.add_image_text).
"""
from __future__ import annotations

import importlib.util
import re
import threading

from qupict.core.config import settings

OCR_LANGS = ["ko", "en"]
OCR_MODEL_NAME = "easyocr"          # DB(기사 문서 images.{이미지}.described_model)에 남기는 이름: VLM 설명과 구분용
VISION_MODEL_NAME = "google-vision" # Vision API로 읽은 글자에 남기는 이름
OCR_MODEL_NAMES = frozenset({OCR_MODEL_NAME, VISION_MODEL_NAME})   # 이 이름이면 VLM 설명이 아니라 OCR 글자
MIN_CONFIDENCE = 0.4                # 이 값보다 자신 없는 글자 조각은 버린다 (EasyOCR)
MIN_TEXT_CHARS = 15                 # 글자(한글·영문·숫자)가 이보다 적으면 "글자 없는 이미지"로 본다
                                    #   (사진 구석의 언론사 워터마크 "ⓒ뉴스1" 같은 것만 있는 경우를 거르려고)
MAX_TEXT_CHARS = 600                # 청크 하나에 넣을 최대 길이 (본문 청크 500자와 비슷하게)

VISION_CONCURRENCY = 8              # Vision API에 동시에 보내는 이미지 수
VISION_TIMEOUT_SECONDS = 20.0       # Vision API 요청 하나를 기다리는 최대 시간
VISION_MAX_BYTES = 4 * 1024 * 1024  # 이보다 큰 이미지 파일은 줄여서 보낸다 (요청 크기 · 전송 시간)

_reader = None
_reader_lock = threading.Lock()     # 모델 불러오기는 한 번만
_run_lock = threading.Lock()        # 한 번에 이미지 하나씩 (같은 모델을 여러 스레드가 동시에 쓰지 않게)
_vision_client = None
_vision_lock = threading.Lock()


def engine() -> str:
    """고른 OCR 엔진: "vision" 또는 "easyocr"."""
    return "vision" if settings.ocr_engine == "vision" else "easyocr"


def is_available() -> bool:
    """고른 엔진의 라이브러리가 설치되어 있는지 (없으면 이미지 단계를 건너뛴다)."""
    module = "google.cloud.vision" if engine() == "vision" else "easyocr"
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:     # 상위 패키지(google.cloud)부터 없을 때
        return False


def model_name() -> str:
    return VISION_MODEL_NAME if engine() == "vision" else OCR_MODEL_NAME


def concurrency() -> int:
    """동시에 읽을 이미지 수. EasyOCR은 한 모델을 한 번에 하나씩만 쓴다."""
    return VISION_CONCURRENCY if engine() == "vision" else 1


_CHAR_RE = re.compile(r"[0-9A-Za-z가-힣]")


def _finish(joined: str) -> str:
    """이은 글자 → 너무 짧으면 "", 길면 MAX_TEXT_CHARS까지 (두 엔진 공통)."""
    if len(_CHAR_RE.findall(joined)) < MIN_TEXT_CHARS:
        return ""
    return joined[:MAX_TEXT_CHARS]


# ---------------------------------------------------------------------------
# EasyOCR
# ---------------------------------------------------------------------------

def get_reader():
    """EasyOCR 모델 (처음 한 번만 불러온다. GPU가 있으면 GPU로)."""
    global _reader
    with _reader_lock:
        if _reader is None:
            import easyocr
            import torch
            _reader = easyocr.Reader(OCR_LANGS, gpu=torch.cuda.is_available(), verbose=False)
        return _reader


def clean_ocr_result(results: list) -> str:
    """EasyOCR 결과 [(좌표, 글자, 자신감)] → 위에서 아래, 왼쪽에서 오른쪽 순서로 이은 글.
    자신 없는 조각은 버리고, 글자가 MIN_TEXT_CHARS보다 적으면 ""."""
    pieces = []
    for box, text, conf in results:
        text = text.strip()
        if conf < MIN_CONFIDENCE or not text:
            continue
        top = min(p[1] for p in box)
        left = min(p[0] for p in box)
        pieces.append((top, left, text))
    if not pieces:
        return ""
    # 줄 단위로 묶기: 위쪽 좌표가 비슷하면(글자 높이의 절반 이내) 같은 줄로 보고 왼쪽부터
    pieces.sort()
    lines: list[list[tuple[float, float, str]]] = []
    for top, left, text in pieces:
        if lines and abs(lines[-1][0][0] - top) < 12:
            lines[-1].append((top, left, text))
        else:
            lines.append([(top, left, text)])
    joined = " / ".join(" ".join(t for _, _, t in sorted(line, key=lambda p: p[1])) for line in lines)
    return _finish(joined)


MAX_OCR_SIDE = 1600                 # 이보다 큰 이미지는 줄여서 읽는다 (속도·GPU 메모리. 기사 글자는 충분히 읽힘)


def _to_image(data: bytes):
    """이미지 파일 → RGB Pillow 이미지 (PNG 투명 배경 · WebP · GIF 첫 장 · CMYK JPEG도 처리), 긴 변 MAX_OCR_SIDE 이하."""
    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im.seek(0)                              # 움직이는 GIF는 첫 장만
        if im.mode in ("RGBA", "LA", "P"):      # 투명 배경은 흰색으로
            im = im.convert("RGBA")
            background = Image.new("RGB", im.size, (255, 255, 255))
            background.paste(im, mask=im.split()[-1])
            im = background
        else:
            im = im.convert("RGB")
        if max(im.size) > MAX_OCR_SIDE:
            im.thumbnail((MAX_OCR_SIDE, MAX_OCR_SIDE))
        return im


def _to_array(data: bytes):
    """이미지 파일 → RGB 배열. EasyOCR에 파일을 그대로 넘기면 OpenCV가 일부 형식(투명 PNG 등)을 못 다뤄 실패했다."""
    import numpy as np
    return np.asarray(_to_image(data))


def _read_easyocr(data: bytes) -> str:
    reader = get_reader()
    try:
        array = _to_array(data)
        with _run_lock:
            results = reader.readtext(array)
    except Exception as e:                      # 깨진 이미지·지원하지 않는 형식
        print(f"  [경고] OCR 실패 ({type(e).__name__}: {str(e)[:80]})")
        return ""
    return clean_ocr_result(results)


# ---------------------------------------------------------------------------
# Google Cloud Vision API
# ---------------------------------------------------------------------------

def _get_vision_client():
    """Vision API 클라이언트 (처음 한 번만 만든다. 여러 스레드가 같이 써도 된다)."""
    global _vision_client
    with _vision_lock:
        if _vision_client is None:
            from google.cloud import vision
            _vision_client = vision.ImageAnnotatorClient()
        return _vision_client


def _shrink_for_vision(data: bytes) -> bytes:
    """너무 큰 파일만 JPEG(긴 변 MAX_OCR_SIDE)로 다시 저장한다. Vision은 JPEG · PNG · GIF · WebP를 그대로 받는다."""
    if len(data) <= VISION_MAX_BYTES:
        return data
    import io
    buf = io.BytesIO()
    _to_image(data).save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def clean_vision_text(text: str) -> str:
    """Vision 결과 글(줄바꿈으로 구분) → 줄을 " / "로 이은 글 (EasyOCR 결과와 같은 모양)."""
    joined = " / ".join(line.strip() for line in text.splitlines() if line.strip())
    return _finish(joined)


def _read_vision(data: bytes) -> str | None:
    """Vision API 글자 인식. 요청이 실패하면(할당량 초과 · 권한 · 네트워크) None: 저장하지 않아 다음 실행 때 다시 읽는다.
    이미지가 깨진 경우처럼 다시 해도 소용없는 실패는 "" (글자 없음으로 저장)."""
    from google.cloud import vision
    try:
        client = _get_vision_client()
    except Exception as e:                      # 인증 정보 없음 등: 설정을 고친 뒤 다시 읽게 None
        print(f"  [경고] Vision API 연결 실패 ({type(e).__name__}: {str(e)[:120]})")
        return None
    try:
        content = _shrink_for_vision(data)
    except Exception as e:                      # 깨진 이미지 · 지원하지 않는 형식
        print(f"  [경고] OCR 실패 ({type(e).__name__}: {str(e)[:80]})")
        return ""
    try:
        resp = client.document_text_detection(
            image=vision.Image(content=content),
            image_context=vision.ImageContext(language_hints=OCR_LANGS),
            timeout=VISION_TIMEOUT_SECONDS,
        )
    except Exception as e:                      # 할당량 초과(429) · 권한(403) · 시간 초과 등
        print(f"  [경고] Vision OCR 요청 실패 ({type(e).__name__}: {str(e)[:120]}). 다음 실행 때 다시 읽는다")
        return None
    if resp.error.message:                      # 요청은 됐지만 이 이미지를 처리하지 못함 (형식 · 크기 등)
        print(f"  [경고] Vision OCR 실패 ({resp.error.message[:120]})")
        return ""
    return clean_vision_text(resp.full_text_annotation.text)


# ---------------------------------------------------------------------------

def read_image_text(data: bytes) -> str | None:
    """이미지 파일 → 이미지 속 글자. 글자가 없거나(사진) 너무 짧으면 "".
    Vision API 요청 실패처럼 나중에 다시 해 볼 실패는 None (EasyOCR은 실패해도 "")."""
    if engine() == "vision":
        return _read_vision(data)
    return _read_easyocr(data)


def ocr_text_chunk(caption: str, text: str) -> str:
    """이미지 청크 내용 (OCR). VLM 설명 청크와 같은 표시([기사 이미지])로 시작해 답변 출처가 '이미지'로 보인다."""
    parts = [f"사진 설명(기사): {caption}" if caption else "", f"이미지 속 글자: {text}"]
    return "[기사 이미지] " + " / ".join(p for p in parts if p)
