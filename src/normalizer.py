"""
src/normalizer.py
- 소스별 RawJob을 공통 스키마 NormalizedJob으로 변환한다.
- 소스가 늘어나면 이 파일에 normalize_<source> 함수를 추가하고
  normalize() 디스패처만 확장한다.
- 지역 정규화도 여기서 처리 (예: "서울특별시" → "서울").
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime

from src.models import NormalizedJob, RawJob


# ─────────────────────────────────────────────────────────────
# 지역 정규화 사전: 다양한 표기를 시/도 단위 단축형으로 통일
# 매치되지 않은 값은 그대로 둔다 (필터 단계에서 target_regions 체크)
# ─────────────────────────────────────────────────────────────
_REGION_MAP = {
    "서울특별시": "서울",
    "서울시": "서울",
    "경기도": "경기",
    "인천광역시": "인천",
    "대전광역시": "대전",
    "세종특별자치시": "세종",
    "세종시": "세종",
    "충청북도": "충북",
    "충청남도": "충남",
    "부산광역시": "부산",
    "대구광역시": "대구",
    "울산광역시": "울산",
    "광주광역시": "광주",
    "전라북도": "전북",
    "전라남도": "전남",
    "경상북도": "경북",
    "경상남도": "경남",
    "제주특별자치도": "제주",
    "제주시": "제주",
    "강원도": "강원",
    "강원특별자치도": "강원",
}


def _normalize_region(region: str) -> str:
    """지역 문자열을 시/도 단축형으로 통일. 쉼표 분리 다중 지역도 처리."""
    if not region:
        return ""
    parts = [p.strip() for p in re.split(r"[,/]", region) if p.strip()]
    normalized = []
    for p in parts:
        normalized.append(_REGION_MAP.get(p, p))
    # 중복 제거하되 순서 유지
    seen: set[str] = set()
    out: list[str] = []
    for p in normalized:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return ",".join(out)


def _yyyymmdd_to_iso(value: str) -> str | None:
    """YYYYMMDD → YYYY-MM-DD. 파싱 실패 시 None."""
    if not value:
        return None
    v = str(value).strip()
    if len(v) != 8 or not v.isdigit():
        return None
    try:
        return datetime.strptime(v, "%Y%m%d").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _make_fingerprint(company: str, title: str, location: str) -> str:
    """중복 판정용 fingerprint: 회사 + 정규화 제목 + 지역의 sha256.

    제목은 공백·특수문자 제거 후 소문자화하여 사소한 표기 차이를 흡수한다.
    """
    def _canonical(s: str) -> str:
        s = s.lower()
        s = re.sub(r"[\s\W_]+", "", s)
        return s
    payload = f"{_canonical(company)}|{_canonical(title)}|{_canonical(location)}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _build_snippet(company: str, title: str, industry: str, job_category: str,
                   experience: str, location: str) -> str:
    """LLM 판정용 요약 텍스트. 필드가 비면 자연스럽게 스킵."""
    pieces = [
        f"회사: {company}",
        f"제목: {title}",
    ]
    if industry:
        pieces.append(f"업종: {industry}")
    if job_category:
        pieces.append(f"직종: {job_category}")
    if experience:
        pieces.append(f"경력: {experience}")
    if location:
        pieces.append(f"지역: {location}")
    return " | ".join(pieces)


# ─────────────────────────────────────────────────────────────
# 소스별 정규화 함수
# ─────────────────────────────────────────────────────────────

def _normalize_public_job(raw: RawJob) -> NormalizedJob:
    """공공기관 채용정보 API 응답 필드 → NormalizedJob."""
    p = raw.payload
    company = str(p.get("instNm", "")).strip()
    title = str(p.get("recrutPbancTtl", "")).strip()
    location = _normalize_region(str(p.get("workRgnNmLst", "")))
    experience = str(p.get("recrutSeNm", "")).strip()  # 예: "신입", "경력", "신입+경력"
    job_category = str(p.get("ncsCdNmLst", "")).strip()
    industry = ""  # 공공기관 API는 별도 업종 필드 없음
    posted_at = _yyyymmdd_to_iso(p.get("pbancBgngYmd", ""))
    deadline = _yyyymmdd_to_iso(p.get("pbancEndYmd", ""))
    url = str(p.get("srcUrl", "")).strip()
    fingerprint = _make_fingerprint(company, title, location)
    snippet = _build_snippet(company, title, industry, job_category, experience, location)

    return NormalizedJob(
        source=raw.source,
        source_id=raw.source_id,
        fingerprint=fingerprint,
        company=company,
        title=title,
        location=location,
        experience=experience,
        industry=industry,
        job_category=job_category,
        posted_at=posted_at or "",
        deadline=deadline,
        url=url,
        raw_snippet=snippet,
    )


# 소스별 디스패처. 새 소스는 여기 등록.
_NORMALIZERS = {
    "public_job": _normalize_public_job,
    # "saramin": _normalize_saramin,       # 승인 후 추가
    # "worknet_bulletin": _normalize_worknet_bulletin,
}


def normalize(raw: RawJob) -> NormalizedJob:
    """소스에 맞는 정규화 함수를 호출."""
    fn = _NORMALIZERS.get(raw.source)
    if fn is None:
        raise ValueError(f"등록되지 않은 source: {raw.source}")
    return fn(raw)


def normalize_all(raws: list[RawJob]) -> list[NormalizedJob]:
    return [normalize(r) for r in raws]
