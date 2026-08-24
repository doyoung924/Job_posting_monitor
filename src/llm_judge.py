"""
src/llm_judge.py
- LLM provider를 선택해 AMBIGUOUS 공고를 판정한다.
- 결과 dict는 provider 무관하게 통일된 스키마.
- 판정 raw 응답은 judgements/{date}/{provider}/*.json 으로 저장되어
  나중에 두 provider를 나란히 비교 측정할 수 있다 (D-07).
- 판정 자체를 스킵하고 싶으면 --dry-run에서 이 모듈을 우회한다.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Literal

from src.config import JUDGEMENTS_DIR
from src.llm.base import LLMProvider
from src.models import FilterResult, JudgedJob, VerdictSource


ProviderName = Literal["gemini", "claude"]


def _load_provider(name: ProviderName) -> LLMProvider:
    """이름에 맞는 provider를 지연 임포트하여 반환."""
    if name == "gemini":
        from src.llm.gemini import GeminiProvider
        return GeminiProvider()
    if name == "claude":
        from src.llm.claude import ClaudeProvider
        return ClaudeProvider()
    raise ValueError(f"알 수 없는 provider: {name}")


def _verdict_source_for(name: ProviderName) -> VerdictSource:
    return "llm_gemini" if name == "gemini" else "llm_claude"


class LLMJudge:
    """AMBIGUOUS로 분류된 공고를 LLM에 넘겨 판정."""

    def __init__(self, provider: ProviderName = "gemini"):
        self.provider_name: ProviderName = provider
        self.provider = _load_provider(provider)

    def judge(self, filter_results: list[FilterResult],
              *, run_date: str | None = None,
              save_raw: bool = True) -> tuple[list[JudgedJob], list[JudgedJob], list[JudgedJob]]:
        """필터 결과 전체를 받아 최종 JudgedJob 리스트를 반환.

        반환: (accepted, rejected_by_filter, judged_by_llm)
          - accepted: 최종 accept (키워드 accept + LLM accept)
          - rejected_by_filter: 필터에서 REJECT된 것 (사유 포함, 리포트에서 별도 출력)
          - judged_by_llm: LLM이 판정한 모든 건 (accept + reject) — 감사용
        """
        run_date = run_date or datetime.now().strftime("%Y-%m-%d")
        accepted: list[JudgedJob] = []
        rejected_by_filter: list[JudgedJob] = []
        judged_by_llm: list[JudgedJob] = []

        for fr in filter_results:
            if fr.verdict == "accept":
                # 키워드에서 즉시 통과
                accepted.append(JudgedJob(
                    job=fr.job,
                    verdict="accept",
                    confidence=1.0,
                    reason=f"키워드 매치: {', '.join(fr.matched_keywords) or '(없음)'}",
                    source_of_verdict="keyword_accept",
                ))
                continue

            if fr.verdict == "reject":
                rejected_by_filter.append(JudgedJob(
                    job=fr.job,
                    verdict="reject",
                    confidence=1.0,
                    reason=fr.reason_text(),
                    source_of_verdict="keyword_accept",  # (필터에서 확정, LLM 아님)
                ))
                continue

            # AMBIGUOUS → LLM에 넘김
            result = self.provider.judge(fr.job.raw_snippet)
            source = _verdict_source_for(self.provider_name)
            judged = JudgedJob(
                job=fr.job,
                verdict=result["verdict"],  # type: ignore[arg-type]
                confidence=float(result["confidence"]),
                reason=result["reason"],
                source_of_verdict=source,
                raw_llm_response=result["raw"],
            )
            judged_by_llm.append(judged)
            if judged.verdict == "accept":
                accepted.append(judged)

            if save_raw:
                self._save_raw(judged, run_date)

        return accepted, rejected_by_filter, judged_by_llm

    def _save_raw(self, judged: JudgedJob, run_date: str) -> None:
        """LLM 판정 원본을 judgements/{date}/{provider}/{fingerprint}.json으로 저장."""
        base: Path = JUDGEMENTS_DIR / run_date / self.provider_name
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"{judged.job.fingerprint}.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(judged.to_dict(), f, ensure_ascii=False, indent=2)
