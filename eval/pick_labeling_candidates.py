"""
eval/pick_labeling_candidates.py
- 현재 수집 데이터에서 "경계선 케이스"를 우선 뽑아 라벨링 후보 리스트를 만든다.
- 명백한 케이스(hard_negative에 걸린 요양·물류)만 모으면 두 모드 A/B의 차이가 안 드러난다.
- 뽑는 우선순위:
    1) 필터 결과가 AMBIGUOUS인 것 (100% 경계선)
    2) region_mismatch로 REJECT되지만 title에 strong_positive/positive 하나라도 매치 (지역만 안 맞는 진짜 관련)
    3) no_match로 REJECT되지만 title에 positive/domain_bonus 매치 (거의 걸린 케이스)
    4) 필터 accept인 것 (강한 양성 확인용)
    5) 부족하면 명백한 hard_negative REJECT 몇 건 (음성 앵커)
- 결과는 eval/ground_truth.yaml에 items로 저장. should_include는 null(사용자 라벨링 대기).
- 이미 존재하는 항목(source_id 기준)은 유지, 새 것만 추가.

사용:
    python -m eval.pick_labeling_candidates --max-items 1000 --target 30
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from src.collectors.public_job import PublicJobCollector
from src.config import KEYWORDS_FILE, load_keyword_config, EVAL_DIR
from src.dedup import dedup
from src.keyword_filter import KeywordFilter
from src.models import FilterResult, NormalizedJob
from src.normalizer import normalize_all


GROUND_TRUTH_FILE = EVAL_DIR / "ground_truth.yaml"


def _text(job: NormalizedJob) -> str:
    return f"{job.title} {job.industry} {job.job_category}".casefold()


def _has_any(text: str, words: list[str]) -> bool:
    return any(w.casefold() in text for w in words if w)


def _bucket(fr: FilterResult, cfg) -> str | None:
    """어느 경계선 버킷에 속하는지 반환. None이면 라벨링 대상 아님."""
    text = _text(fr.job)
    if fr.verdict == "ambiguous":
        return "boundary_ambiguous"
    if fr.verdict == "accept":
        return "clear_positive"
    # reject 계열
    if fr.rejection_reason == "region_mismatch":
        # 지역만 안 맞고 title은 관련 있는 것만 후보
        if _has_any(text, cfg.strong_positive) or _has_any(text, cfg.positive):
            return "boundary_region_ok_content"
        return None
    if fr.rejection_reason == "no_match":
        # title에 관련어 하나라도 있으면 "거의 걸린" 케이스
        if _has_any(text, cfg.positive) or _has_any(text, cfg.domain_bonus):
            return "boundary_no_match_near"
        return None
    # hard_negative / experience_negative는 명백한 음성 (앵커 용도로 소수만)
    if fr.rejection_reason in ("hard_negative", "experience_negative"):
        return "clear_negative"
    return None


def _load_existing() -> dict:
    if not GROUND_TRUTH_FILE.exists():
        return {"items": []}
    with open(GROUND_TRUTH_FILE, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if "items" not in data or data["items"] is None:
        data["items"] = []
    return data


def _save(data: dict) -> None:
    with open(GROUND_TRUTH_FILE, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


def _item_from(fr: FilterResult, bucket: str) -> dict:
    return {
        "source_id": fr.job.source_id,
        "fingerprint": fr.job.fingerprint,
        "source": fr.job.source,
        "company": fr.job.company,
        "title": fr.job.title,
        "location": fr.job.location,
        "job_category": fr.job.job_category,
        "should_include": None,   # 사용자 라벨링 대기
        "reason": "",
        "bucket": bucket,
        "filter_verdict_at_pick": fr.verdict,
        "filter_rejection_at_pick": fr.rejection_reason,
    }


# ─────────────────────────────────────────────────────────────
# 버킷별 목표 비율 (합 = target)
# 경계선 3종을 두텁게, 명백한 양/음은 앵커로만
# ─────────────────────────────────────────────────────────────
_BUCKET_PRIORITY = [
    "boundary_ambiguous",       # 최우선
    "boundary_region_ok_content",
    "boundary_no_match_near",
    "clear_positive",
    "clear_negative",
]


def pick(max_items: int, target: int) -> tuple[list[dict], dict[str, int]]:
    collector = PublicJobCollector()
    raws = collector.fetch(max_items=max_items)
    normalized = normalize_all(raws)
    # 진행 중만
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    active = [j for j in normalized if not j.deadline or j.deadline >= today]
    unique, _ = dedup(active)

    cfg = load_keyword_config(KEYWORDS_FILE)
    kf = KeywordFilter(cfg)
    results = kf.classify_all(unique)

    # 버킷별로 분류
    buckets: dict[str, list[FilterResult]] = {b: [] for b in _BUCKET_PRIORITY}
    for fr in results:
        b = _bucket(fr, cfg)
        if b:
            buckets[b].append(fr)

    # 목표 30건: 경계선 최대한, 부족하면 clear로 채움. 각 버킷 최대치는 target의 60%로 캡.
    picked: list[FilterResult] = []
    per_bucket_cap = max(1, int(target * 0.6))
    for b in _BUCKET_PRIORITY:
        take = min(per_bucket_cap, len(buckets[b]), target - len(picked))
        picked.extend(buckets[b][:take])
        if len(picked) >= target:
            break

    counts = {b: sum(1 for x in picked if _bucket(x, cfg) == b) for b in _BUCKET_PRIORITY}
    items = [_item_from(fr, _bucket(fr, cfg)) for fr in picked]  # type: ignore[arg-type]
    return items, counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-items", type=int, default=None,
                        help="수집 최대 건수. 미지정이면 전체 (약 113k, API 호출 ~113회)")
    parser.add_argument("--target", type=int, default=30, help="라벨링 후보 목표 건수")
    args = parser.parse_args(argv)

    print(f"수집 시작 (max_items={args.max_items or '전체'})")
    new_items, counts = pick(args.max_items, args.target)
    print(f"버킷별 후보: {counts}")

    existing = _load_existing()
    existing_ids = {(x.get("source"), x.get("source_id")) for x in existing["items"]}
    added = 0
    for item in new_items:
        key = (item["source"], item["source_id"])
        if key in existing_ids:
            continue
        existing["items"].append(item)
        added += 1

    _save(existing)
    print(f"eval/ground_truth.yaml 에 {added}건 추가 (기존 {len(existing['items']) - added}건 유지)")
    print("이제 각 항목의 should_include를 true/false로 채운 뒤 measure.py를 실행하라.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
