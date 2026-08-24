"""
src/collectors/base.py
- Collector의 공통 인터페이스(ABC)를 정의한다.
- 소스별 collector는 이 클래스를 상속받아 fetch()를 구현한다.
- fetch()는 RawJob 리스트를 반환하고, 정규화는 normalizer.py에서 담당한다.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from src.models import RawJob


class Collector(ABC):
    """모든 소스별 collector가 구현해야 하는 인터페이스."""

    #: 소스 식별자. RawJob.source에 그대로 들어간다.
    source_name: str

    @abstractmethod
    def fetch(self, *, max_items: int | None = None) -> list[RawJob]:
        """소스에서 원본 채용공고를 가져와 RawJob 리스트로 반환.

        Args:
            max_items: 최대 수집 건수. None이면 소스가 허용하는 만큼.

        Returns:
            RawJob 리스트. 필터·정규화는 뒷단에서 담당.
        """
        raise NotImplementedError
