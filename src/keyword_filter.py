"""
src/keyword_filter.py
- NormalizedJob에 대해 3분류(ACCEPT / REJECT / AMBIGUOUS)를 수행한다.
- 판정 순서(D-06 고정):
    1) hard_negative       → 즉시 REJECT (매치 단어까지 기록)
    2) experience_negative → REJECT
    3) region_mismatch     → REJECT (target_regions에 없으면)
    4) strong_positive + (domain_bonus OR 이미 제조업 성격) → ACCEPT
    5) positive만 있음     → AMBIGUOUS (LLM 판정에)
    6) 아무 것도 안 걸림   → REJECT (no_match)
- 매칭 대상: (title + " " + industry + " " + job_category) 를 소문자화한 텍스트.
- REJECT 사유는 FilterResult.rejection_reason에 기록되어 나중에 미검출 원인 추적에 사용된다 (D-10).
"""

from __future__ import annotations

from src.config import KeywordConfig, load_keyword_config
from src.models import FilterResult, NormalizedJob


class KeywordFilter:
    """3분류 키워드 필터."""

    def __init__(self, config: KeywordConfig | None = None):
        self.config = config or load_keyword_config()
        # 대소문자 무시를 위해 미리 casefold 사본 준비
        self._hard_negative = [(w, w.casefold()) for w in self.config.hard_negative]
        self._exp_negative = [(w, w.casefold()) for w in self.config.experience_negative]
        self._strong_positive = [(w, w.casefold()) for w in self.config.strong_positive]
        self._positive = [(w, w.casefold()) for w in self.config.positive]
        self._domain_bonus = [(w, w.casefold()) for w in self.config.domain_bonus]
        self._target_regions = set(self.config.target_regions)

    # ─────────────────────────────────────────────────────────
    # public API
    # ─────────────────────────────────────────────────────────
    def classify(self, job: NormalizedJob) -> FilterResult:
        text = self._build_matchable_text(job).casefold()

        # 1) hard_negative 검사 (최우선)
        matched_neg = self._first_match(text, self._hard_negative)
        if matched_neg is not None:
            return FilterResult(
                job=job,
                verdict="reject",
                rejection_reason="hard_negative",
                matched_negative_word=matched_neg,
            )

        # 2) experience_negative 검사
        matched_exp = self._first_match(text, self._exp_negative)
        if matched_exp is not None:
            return FilterResult(
                job=job,
                verdict="reject",
                rejection_reason="experience_negative",
                matched_negative_word=matched_exp,
            )

        # 3) 지역 검사 (target_regions 밖이면 reject)
        if job.location and not self._region_matches(job.location):
            return FilterResult(
                job=job,
                verdict="reject",
                rejection_reason="region_mismatch",
            )

        # 4) strong_positive + domain 검사 → ACCEPT
        matched_strong = self._all_matches(text, self._strong_positive)
        matched_domain = self._all_matches(text, self._domain_bonus)
        if matched_strong and matched_domain:
            return FilterResult(
                job=job,
                verdict="accept",
                matched_keywords=matched_strong + matched_domain,
            )

        # 5) positive만 있으면 AMBIGUOUS
        matched_pos = self._all_matches(text, self._positive)
        if matched_strong or matched_pos:
            return FilterResult(
                job=job,
                verdict="ambiguous",
                matched_keywords=matched_strong + matched_pos + matched_domain,
            )

        # 6) 아무 것도 안 걸림
        return FilterResult(
            job=job,
            verdict="reject",
            rejection_reason="no_match",
        )

    def classify_all(self, jobs: list[NormalizedJob]) -> list[FilterResult]:
        return [self.classify(j) for j in jobs]

    # ─────────────────────────────────────────────────────────
    # 내부 유틸
    # ─────────────────────────────────────────────────────────
    @staticmethod
    def _build_matchable_text(job: NormalizedJob) -> str:
        # 판정에 사용되는 필드들을 이어붙임
        return " ".join([job.title or "", job.industry or "", job.job_category or ""])

    @staticmethod
    def _first_match(text: str, patterns: list[tuple[str, str]]) -> str | None:
        """첫 매치된 원본 단어 반환. 없으면 None."""
        for original, folded in patterns:
            if folded and folded in text:
                return original
        return None

    @staticmethod
    def _all_matches(text: str, patterns: list[tuple[str, str]]) -> list[str]:
        """매치된 모든 원본 단어 반환 (중복 제거)."""
        out: list[str] = []
        seen: set[str] = set()
        for original, folded in patterns:
            if folded and folded in text and original not in seen:
                seen.add(original)
                out.append(original)
        return out

    def _region_matches(self, location: str) -> bool:
        # location은 정규화되어 있음 (예: "서울,경기")
        parts = [p.strip() for p in location.split(",") if p.strip()]
        return any(p in self._target_regions for p in parts)
