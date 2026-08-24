"""
src/storage.py
- 이전 실행 결과를 state/state.json에 저장한다.
- fingerprint를 key로 하여 first_seen / last_seen / last_verdict를 기록.
- 신규 판정과 대조해 "이번 실행에서 처음 등장한 accept 공고"만 리포트 대상으로 반환.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from src.config import STATE_FILE
from src.models import JudgedJob


class Storage:
    """state.json 관리. 신규 판정과 이전 상태를 비교."""

    def __init__(self, path: Path = STATE_FILE):
        self.path = path
        self._state: dict[str, dict[str, Any]] = self._load()

    def _load(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            # 손상된 state는 무시하고 새로 시작 (백업만 남김)
            self.path.rename(self.path.with_suffix(".corrupted.json"))
            return {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._state, f, ensure_ascii=False, indent=2)

    def diff_and_update(self, accepted: list[JudgedJob]) -> list[JudgedJob]:
        """accept 판정 리스트 중 이전 실행에 없던 신규만 반환. state는 업데이트."""
        now_iso = datetime.now().isoformat(timespec="seconds")
        new_ones: list[JudgedJob] = []
        for j in accepted:
            fp = j.job.fingerprint
            prior = self._state.get(fp)
            if prior is None:
                new_ones.append(j)
                self._state[fp] = {
                    "first_seen": now_iso,
                    "last_seen": now_iso,
                    "last_verdict": j.verdict,
                    "company": j.job.company,
                    "title": j.job.title,
                    "url": j.job.url,
                    "source": j.job.source,
                }
            else:
                prior["last_seen"] = now_iso
                prior["last_verdict"] = j.verdict
        return new_ones

    def prune_expired(self, active_deadlines: dict[str, str | None]) -> int:
        """deadline이 지난 fingerprint를 정리. 반환: 삭제 건수.

        active_deadlines: fingerprint → deadline(ISO) 매핑.
        state에는 있는데 매핑에 없거나 deadline이 오늘보다 앞이면 삭제.
        """
        today = datetime.now().strftime("%Y-%m-%d")
        to_delete: list[str] = []
        for fp in list(self._state.keys()):
            deadline = active_deadlines.get(fp)
            if deadline and deadline < today:
                to_delete.append(fp)
        for fp in to_delete:
            del self._state[fp]
        return len(to_delete)
