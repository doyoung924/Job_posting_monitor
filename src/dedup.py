"""
src/dedup.py
- fingerprint(회사+정규화 제목+지역 해시) 기준으로 중복 공고를 제거한다.
- 소스가 다른데 같은 공고인 경우도 fingerprint가 같으면 하나로 병합.
- 병합 시 여러 source_id를 잃지 않도록 첫 번째 것을 유지 + 개수만 반환.
"""

from __future__ import annotations

from src.models import NormalizedJob


def dedup(jobs: list[NormalizedJob]) -> tuple[list[NormalizedJob], int]:
    """fingerprint 중복 제거. 반환: (유일 리스트, 제거된 건수)."""
    seen: set[str] = set()
    unique: list[NormalizedJob] = []
    dropped = 0
    for j in jobs:
        if j.fingerprint in seen:
            dropped += 1
            continue
        seen.add(j.fingerprint)
        unique.append(j)
    return unique, dropped
