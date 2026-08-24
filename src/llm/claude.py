"""
src/llm/claude.py
- Anthropic Claude provider. Gemini 판정이 부족할 때 전환/비교 용도.
- anthropic SDK 사용 (선택 의존성). 실제 사용 시 requirements.txt에 `anthropic` 추가 필요.
- 기본 모델: claude-haiku-4-5 (사용자 결정 D-07에 따라).
"""

from __future__ import annotations

import json
import re
from typing import Any

from src.config import ANTHROPIC_API_KEY
from src.llm.base import LLMProvider, LLMVerdictDict, SYSTEM_PROMPT


DEFAULT_MODEL = "claude-haiku-4-5"


class ClaudeProvider(LLMProvider):
    """Anthropic Claude 판정 provider (지연 임포트)."""

    name = "claude"

    def __init__(self, model_name: str = DEFAULT_MODEL, api_key: str = ANTHROPIC_API_KEY):
        if not api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY가 비어 있다. Claude 전환 시 .env에 키를 설정하라."
            )
        try:
            import anthropic  # type: ignore
        except ImportError as e:
            raise RuntimeError(
                "anthropic 패키지가 설치되어 있지 않다. "
                "pip install anthropic 후 사용하라."
            ) from e
        self._anthropic = anthropic
        self._client = anthropic.Anthropic(api_key=api_key)
        self.model_name = model_name

    def judge(self, snippet: str) -> LLMVerdictDict:
        user_prompt = f"공고 정보:\n{snippet}\n\n위 공고를 판정하라."
        raw_text = ""
        raw_obj: dict[str, Any] = {}
        try:
            msg = self._client.messages.create(
                model=self.model_name,
                system=SYSTEM_PROMPT,
                max_tokens=256,
                temperature=0.0,
                messages=[{"role": "user", "content": user_prompt}],
            )
            # Claude 응답에서 텍스트 추출
            for block in getattr(msg, "content", []) or []:
                if getattr(block, "type", None) == "text":
                    raw_text += getattr(block, "text", "") or ""
            raw_obj = {"text": raw_text, "model": self.model_name}
        except Exception as e:
            return {
                "verdict": "reject",
                "confidence": 0.0,
                "reason": f"LLM 호출 실패: {type(e).__name__}: {e}",
                "raw": {"error": str(e)},
            }

        parsed = self._parse_json(raw_text)
        if parsed is None:
            return {
                "verdict": "reject",
                "confidence": 0.0,
                "reason": "LLM 응답을 JSON으로 파싱하지 못했다.",
                "raw": raw_obj,
            }

        verdict = str(parsed.get("verdict", "reject")).lower()
        if verdict not in ("accept", "reject"):
            verdict = "reject"
        try:
            confidence = float(parsed.get("confidence", 0.0))
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        reason = str(parsed.get("reason", "")).strip() or "이유 없음"

        return {
            "verdict": verdict,
            "confidence": confidence,
            "reason": reason,
            "raw": raw_obj,
        }

    @staticmethod
    def _parse_json(text: str) -> dict | None:
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
        return None
