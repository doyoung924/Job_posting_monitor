"""
src/llm/base.py
- LLM provider들의 공통 인터페이스.
- 판정 결과는 provider와 무관하게 아래 dict 스키마로 통일한다:
    {
      "verdict": "accept" | "reject",
      "confidence": float 0.0~1.0,
      "reason": str,
      "raw": dict  # provider 원본 응답 (비교·재현용)
    }
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TypedDict


class LLMVerdictDict(TypedDict):
    verdict: str          # "accept" | "reject"
    confidence: float
    reason: str
    raw: dict


# 판정에 사용되는 공통 시스템 프롬프트.
# provider마다 이 프롬프트를 그대로 씀. 프롬프트 변경 시 D-XX로 결정 기록.
SYSTEM_PROMPT = """당신은 사용자의 채용 조건에 공고가 맞는지 판정하는 도우미다.

사용자 조건:
- 직무: 비전 AI / 컴퓨터 비전 / 머신러닝·딥러닝 엔지니어 / 제조 데이터 분석 / 스마트팩토리 / 공정·품질 데이터 기반 R&D
- 도메인 우선순위: 반도체 > 이차전지 > 디스플레이 > 기타 제조업
- 경력: 신입 또는 신입~3년 이하 (경력 4년 이상 명시된 것은 제외)
- 지역: 수도권(서울/경기/인천) 및 충청권(대전/세종/충북/충남) 우선

판정 원칙:
- "제조업 현장의 AI/데이터/공정 관련"이면 accept.
- "AI/데이터가 제목에 있어도 정책 연구·행정 통계·사회과학 조사"면 reject.
- "SW/일반 IT 개발(웹·앱·게임 등)"은 reject.
- 데이터 분석이라도 제조 도메인이면 accept, 서비스업/공공행정이면 reject.

반드시 아래 JSON 형식으로만 답하라. 다른 텍스트는 절대 붙이지 마라.
{
  "verdict": "accept" 또는 "reject",
  "confidence": 0.0에서 1.0 사이의 실수,
  "reason": "간결한 한 문장 이유"
}
"""


class LLMProvider(ABC):
    """LLM provider의 공통 인터페이스."""

    name: str  # "gemini" | "claude"

    @abstractmethod
    def judge(self, snippet: str) -> LLMVerdictDict:
        """공고 요약을 받아 판정. 스키마는 LLMVerdictDict."""
        raise NotImplementedError
