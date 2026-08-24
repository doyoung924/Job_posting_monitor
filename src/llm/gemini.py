"""
src/llm/gemini.py
- Google Gemini 무료 티어를 사용한 LLM provider.
- google-generativeai SDK 사용.
- 응답을 JSON으로 파싱해 공통 스키마(LLMVerdictDict)로 반환.
- JSON 파싱 실패 시 confidence 0으로 reject 하고 raw에 원본 텍스트 저장.
"""

from __future__ import annotations

import json
import re
from typing import Any

import google.generativeai as genai

from src.config import GEMINI_API_KEY
from src.llm.base import LLMProvider, LLMVerdictDict, SYSTEM_PROMPT


DEFAULT_MODEL = "gemini-3.6-flash"  # 무료 티어에서 사용 가능한 최신 flash 모델 (2026-08 기준)


class GeminiProvider(LLMProvider):
    """Gemini 판정 provider."""

    name = "gemini"

    def __init__(self, model_name: str = DEFAULT_MODEL, api_key: str = GEMINI_API_KEY):
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY가 비어 있다. .env에 키를 설정하라. "
                "(오타 GEMINAI_API_KEY가 아니라 GEMINI_API_KEY여야 함)"
            )
        genai.configure(api_key=api_key)
        self.model_name = model_name
        # 시스템 프롬프트를 system_instruction으로 주입
        self._model = genai.GenerativeModel(
            model_name=model_name,
            system_instruction=SYSTEM_PROMPT,
            generation_config={
                "response_mime_type": "application/json",
                "temperature": 0.0,
            },
        )

    def judge(self, snippet: str) -> LLMVerdictDict:
        user_prompt = f"공고 정보:\n{snippet}\n\n위 공고를 판정하라."
        raw_text = ""
        raw_obj: dict[str, Any] = {}
        try:
            resp = self._model.generate_content(user_prompt)
            raw_text = getattr(resp, "text", "") or ""
            raw_obj = {"text": raw_text}
        except Exception as e:  # 호출 실패 시 안전한 fallback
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
        """response_mime_type=json이라도 안전하게 파싱. 실패 시 None."""
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 혹시 ```json ... ``` 포맷으로 왔을 경우 대비
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
        return None
