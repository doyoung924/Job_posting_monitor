"""
src/config.py
- 프로젝트 전역 설정을 로드한다.
- 환경변수(.env)와 YAML 설정 파일(config/keywords.yaml)을 한 곳에서 관리.
- 다른 모듈은 여기서 export 하는 값만 참조해서 경로·키 사용을 일원화한다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv


# ─────────────────────────────────────────────────────────────
# 경로 정의: 프로젝트 루트를 기준으로 모든 경로를 절대경로화
# ─────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent

CONFIG_DIR = PROJECT_ROOT / "config"
STATE_DIR = PROJECT_ROOT / "state"
OUTPUT_DIR = PROJECT_ROOT / "output"
JUDGEMENTS_DIR = PROJECT_ROOT / "judgements"
EVAL_DIR = PROJECT_ROOT / "eval"

STATE_FILE = STATE_DIR / "state.json"
KEYWORDS_FILE = CONFIG_DIR / "keywords.yaml"


# ─────────────────────────────────────────────────────────────
# 환경변수 로드 (.env)
# ─────────────────────────────────────────────────────────────
load_dotenv(PROJECT_ROOT / ".env")

PUBLIC_JOB_API_KEY = os.getenv("PUBLIC_JOB_API_KEY", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")


# ─────────────────────────────────────────────────────────────
# 키워드 설정 로드
# ─────────────────────────────────────────────────────────────
@dataclass
class KeywordConfig:
    hard_negative: list[str]
    experience_negative: list[str]
    strong_positive: list[str]
    positive: list[str]
    domain_bonus: list[str]
    target_regions: list[str]


def load_keyword_config(path: Path = KEYWORDS_FILE) -> KeywordConfig:
    """config/keywords.yaml을 읽어 KeywordConfig로 반환."""
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return KeywordConfig(
        hard_negative=list(data.get("hard_negative", [])),
        experience_negative=list(data.get("experience_negative", [])),
        strong_positive=list(data.get("strong_positive", [])),
        positive=list(data.get("positive", [])),
        domain_bonus=list(data.get("domain_bonus", [])),
        target_regions=list(data.get("target_regions", [])),
    )


# ─────────────────────────────────────────────────────────────
# 디렉토리 보장 유틸
# ─────────────────────────────────────────────────────────────
def ensure_dirs() -> None:
    """실행 시점에 필요한 디렉토리를 미리 만든다."""
    for d in (STATE_DIR, OUTPUT_DIR, JUDGEMENTS_DIR):
        d.mkdir(parents=True, exist_ok=True)
