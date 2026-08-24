"""
src/models.py
- 파이프라인 전체에서 공용으로 쓰는 데이터 모델을 정의한다.
- 소스별 원본은 RawJob(dict 원본 + source 정보)로, 정규화 후는 NormalizedJob으로,
  키워드 필터 결과는 FilterResult, 최종 판정은 JudgedJob으로 표현한다.
- 뒷단(중복제거·필터·판정·출력)이 소스와 무관하게 동작하도록 스키마 통일이 목적.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Literal, Optional


# ─────────────────────────────────────────────────────────────
# 원본 응답 (Collector가 최소 가공만 해서 반환)
# ─────────────────────────────────────────────────────────────
@dataclass
class RawJob:
    source: str            # "public_job" | "saramin" | "worknet_bulletin" 등
    source_id: str         # 소스 내 고유 ID (문자열로 통일)
    payload: dict          # 원본 응답 dict 그대로 (디버깅/재현용)


# ─────────────────────────────────────────────────────────────
# 정규화된 공고 (뒷단 모두 이걸 사용)
# ─────────────────────────────────────────────────────────────
@dataclass
class NormalizedJob:
    source: str
    source_id: str
    fingerprint: str        # 중복 판정용 sha256 (회사 + 정규화 제목 + 지역)
    company: str
    title: str
    location: str           # 시/도 단위 정규화 (예: "서울", "경기", "대전,세종")
    experience: str         # "신입" | "경력N년" | "경력무관" | "신입+경력" 등
    industry: str           # 원본 업종명 (없으면 "")
    job_category: str       # 원본 직종명 (없으면 "")
    posted_at: str          # ISO 8601 날짜 (YYYY-MM-DD)
    deadline: Optional[str] # ISO 8601 or None
    url: str
    raw_snippet: str        # LLM 판정용 요약 텍스트

    def to_dict(self) -> dict:
        return asdict(self)


# ─────────────────────────────────────────────────────────────
# 키워드 필터 결과
# verdict: accept | reject | ambiguous
# rejection_reason: reject일 때만 채움 (미검출 추적용, D-10)
# ─────────────────────────────────────────────────────────────
FilterVerdict = Literal["accept", "reject", "ambiguous"]
RejectionReason = Literal["hard_negative", "experience_negative", "region_mismatch", "no_match"]


@dataclass
class FilterResult:
    job: NormalizedJob
    verdict: FilterVerdict
    matched_keywords: list[str] = field(default_factory=list)  # 매치된 키워드들
    rejection_reason: Optional[RejectionReason] = None          # reject일 때만
    matched_negative_word: Optional[str] = None                 # hard_negative 매치 시 단어

    def to_dict(self) -> dict:
        return {
            "job": self.job.to_dict(),
            "verdict": self.verdict,
            "matched_keywords": self.matched_keywords,
            "rejection_reason": self.rejection_reason,
            "matched_negative_word": self.matched_negative_word,
        }

    def reason_text(self) -> str:
        """리포트/판정에 쓸 사람 읽기용 사유 문자열."""
        if self.verdict == "accept":
            return f"키워드 매치: {', '.join(self.matched_keywords) or '(없음)'}"
        if self.verdict == "ambiguous":
            return f"AMBIGUOUS 매치: {', '.join(self.matched_keywords) or '(없음)'}"
        rr = self.rejection_reason or "unknown"
        if rr == "hard_negative":
            return f"hard_negative 매치: {self.matched_negative_word}"
        if rr == "experience_negative":
            return f"experience_negative 매치: {self.matched_negative_word}"
        if rr == "region_mismatch":
            return f"지역 조건 불일치: {self.job.location}"
        return "매칭 키워드 없음 (no_match)"


# ─────────────────────────────────────────────────────────────
# LLM 판정 결과 (provider 무관하게 통일된 스키마)
# ─────────────────────────────────────────────────────────────
LLMVerdict = Literal["accept", "reject"]
VerdictSource = Literal["keyword_accept", "llm_gemini", "llm_claude", "user"]


@dataclass
class JudgedJob:
    job: NormalizedJob
    verdict: LLMVerdict
    confidence: float                       # 0.0~1.0
    reason: str
    source_of_verdict: VerdictSource
    raw_llm_response: Optional[dict] = None # provider 비교용 원본 저장

    def to_dict(self) -> dict:
        return {
            "job": self.job.to_dict(),
            "verdict": self.verdict,
            "confidence": self.confidence,
            "reason": self.reason,
            "source_of_verdict": self.source_of_verdict,
            "raw_llm_response": self.raw_llm_response,
        }
