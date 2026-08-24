"""
src/collectors/public_job.py
- 공공데이터포털의 "재정경제부_공공기관 채용정보 조회서비스" API 수집기.
- Base URL: https://apis.data.go.kr/1051000/recruitment/list
- 인증: 쿼리 파라미터 serviceKey (문자열)
- 응답: JSON. result 배열에 공고 dict, totalCount에 전체 건수.
- 하루 개발계정 1,000회 제한. numOfRows=1000 최대. 페이지네이션.
"""

from __future__ import annotations

import time
from typing import Any

import requests

from src.collectors.base import Collector
from src.config import PUBLIC_JOB_API_KEY
from src.models import RawJob


API_BASE_URL = "https://apis.data.go.kr/1051000/recruitment/list"
DEFAULT_PAGE_SIZE = 1000  # API 허용 최대치. 하루 쿼터를 아끼기 위해 최대치 사용.
REQUEST_TIMEOUT = 15
RETRY_COUNT = 2
RETRY_BACKOFF_SEC = 2.0


class PublicJobCollector(Collector):
    """공공기관 채용정보 조회서비스 수집기."""

    source_name = "public_job"

    def __init__(self, api_key: str = PUBLIC_JOB_API_KEY):
        if not api_key:
            raise RuntimeError(
                "PUBLIC_JOB_API_KEY가 비어 있다. .env에 키를 설정하라."
            )
        self.api_key = api_key

    def fetch(self, *, max_items: int | None = None) -> list[RawJob]:
        """페이지네이션으로 공고 수집. max_items=None이면 전체.

        API 하루 쿼터(1,000회)를 초과하지 않도록 호출자가 max_items를 지정하는 것을 권장.
        """
        results: list[RawJob] = []
        page = 1
        while True:
            payload = self._fetch_page(page=page, per_page=DEFAULT_PAGE_SIZE)
            items = payload.get("result", []) or []
            total_count = int(payload.get("totalCount", 0) or 0)

            for item in items:
                sid = str(item.get("recrutPblntSn", ""))
                if not sid:
                    # 고유 ID 없으면 스킵 (재현 불가)
                    continue
                results.append(RawJob(
                    source=self.source_name,
                    source_id=sid,
                    payload=item,
                ))
                if max_items is not None and len(results) >= max_items:
                    return results

            # 종료 조건: 응답이 비었거나, totalCount를 다 훑음
            if not items or page * DEFAULT_PAGE_SIZE >= total_count:
                break
            page += 1

        return results

    def _fetch_page(self, *, page: int, per_page: int) -> dict[str, Any]:
        """단일 페이지 호출. 재시도 포함."""
        params = {
            "serviceKey": self.api_key,
            "numOfRows": per_page,
            "pageNo": page,
        }
        last_error: Exception | None = None
        for attempt in range(RETRY_COUNT + 1):
            try:
                resp = requests.get(
                    API_BASE_URL,
                    params=params,
                    timeout=REQUEST_TIMEOUT,
                )
                resp.raise_for_status()
                data = resp.json()
                if int(data.get("resultCode", 0)) != 200:
                    raise RuntimeError(
                        f"API 오류: resultCode={data.get('resultCode')}, "
                        f"msg={data.get('resultMsg')}"
                    )
                return data
            except (requests.RequestException, ValueError, RuntimeError) as e:
                last_error = e
                if attempt < RETRY_COUNT:
                    time.sleep(RETRY_BACKOFF_SEC * (attempt + 1))
                    continue
        raise RuntimeError(f"공공기관 API 호출 실패 (page={page}): {last_error}")
