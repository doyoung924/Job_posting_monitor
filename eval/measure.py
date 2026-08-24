"""
eval/measure.py
- 트랙 A(파이프라인 정확성) 정량 측정.
- ground_truth.yaml의 라벨된 항목에 대해 두 필터 모드를 나란히 비교한다.
    - 모드 A: 현재 방식 (ACCEPT 자동통과, AMBIGUOUS만 LLM)
    - 모드 B: REJECT만 키워드로 걸러내고 나머지 전부 LLM
- 지표:
    - Precision / Recall / F1
    - LLM 호출 건수
    - 미검출 목록 (양성인데 놓친 것) — 두 모드 각각
    - 과검출 목록 (음성인데 통과된 것) — 두 모드 각각
- 표본 크기가 통계적으로 유의미한지도 함께 알림 (최소 30건 권장, 양성 10+ 음성 10+).

사용:
    python -m eval.measure                # ground_truth 기준 A/B 비교
    python -m eval.measure --skip-llm     # LLM 호출 없이 필터 결과만으로 계산 (근사)
    python -m eval.measure --provider claude
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from src.collectors.public_job import PublicJobCollector
from src.config import EVAL_DIR
from src.dedup import dedup
from src.keyword_filter import KeywordFilter
from src.llm_judge import LLMJudge
from src.models import FilterResult, JudgedJob, NormalizedJob
from src.normalizer import normalize_all


GROUND_TRUTH_FILE = EVAL_DIR / "ground_truth.yaml"

MIN_SAMPLE = 30
MIN_POS = 10
MIN_NEG = 10


# ─────────────────────────────────────────────────────────────
# 정답 세트 로드
# ─────────────────────────────────────────────────────────────
def _load_ground_truth() -> list[dict]:
    if not GROUND_TRUTH_FILE.exists():
        return []
    with open(GROUND_TRUTH_FILE, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    items = data.get("items") or []
    # should_include 라벨된 것만 사용
    return [x for x in items if x.get("should_include") in (True, False)]


def _lookup_index(items: list[dict]) -> dict[tuple[str, str], dict]:
    return {(x["source"], str(x["source_id"])): x for x in items}


# ─────────────────────────────────────────────────────────────
# 지표 계산
# ─────────────────────────────────────────────────────────────
@dataclass
class Metrics:
    tp: int
    fp: int
    tn: int
    fn: int

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if (self.tp + self.fp) > 0 else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if (self.tp + self.fn) > 0 else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) > 0 else 0.0


def _score(predictions: dict[str, bool], truth_index: dict[tuple[str, str], dict],
           source: str) -> tuple[Metrics, list[dict], list[dict]]:
    """predictions: source_id → 예측 accept 여부. truth_index: (source, source_id) → gt item.
    반환: (Metrics, 미검출 목록, 과검출 목록)
    """
    tp = fp = tn = fn = 0
    missed: list[dict] = []  # 양성인데 우리가 reject (미검출)
    over: list[dict] = []    # 음성인데 우리가 accept (과검출)
    for (src, sid), gt in truth_index.items():
        if src != source:
            continue
        y_true: bool = bool(gt["should_include"])
        y_pred: bool = predictions.get(str(sid), False)
        if y_true and y_pred:
            tp += 1
        elif not y_true and y_pred:
            fp += 1
            over.append(gt)
        elif y_true and not y_pred:
            fn += 1
            missed.append(gt)
        else:
            tn += 1
    return Metrics(tp, fp, tn, fn), missed, over


# ─────────────────────────────────────────────────────────────
# 두 모드 실행
# ─────────────────────────────────────────────────────────────
def _mode_a_predict(filter_results: list[FilterResult], judge: LLMJudge | None) -> tuple[dict[str, bool], int]:
    """모드 A: ACCEPT는 자동통과, AMBIGUOUS만 LLM. REJECT는 그대로."""
    predictions: dict[str, bool] = {}
    llm_calls = 0
    for fr in filter_results:
        sid = fr.job.source_id
        if fr.verdict == "accept":
            predictions[sid] = True
        elif fr.verdict == "reject":
            predictions[sid] = False
        else:  # ambiguous → LLM
            if judge is None:
                predictions[sid] = False  # LLM 스킵 시 보수적으로
            else:
                result = judge.provider.judge(fr.job.raw_snippet)
                llm_calls += 1
                predictions[sid] = result["verdict"] == "accept"
    return predictions, llm_calls


def _mode_b_predict(filter_results: list[FilterResult], judge: LLMJudge | None) -> tuple[dict[str, bool], int]:
    """모드 B: hard_negative/experience_negative/region_mismatch만 REJECT, 나머지 전부 LLM."""
    predictions: dict[str, bool] = {}
    llm_calls = 0
    for fr in filter_results:
        sid = fr.job.source_id
        # 확실한 reject만 필터로 처리
        if fr.verdict == "reject" and fr.rejection_reason in (
            "hard_negative", "experience_negative", "region_mismatch"
        ):
            predictions[sid] = False
            continue
        # 나머지(accept, ambiguous, no_match) 모두 LLM
        if judge is None:
            # LLM 스킵 시 필터의 accept만 살림
            predictions[sid] = (fr.verdict == "accept")
        else:
            result = judge.provider.judge(fr.job.raw_snippet)
            llm_calls += 1
            predictions[sid] = result["verdict"] == "accept"
    return predictions, llm_calls


# ─────────────────────────────────────────────────────────────
# 실행 흐름
# ─────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-items", type=int, default=1000)
    parser.add_argument("--provider", default="gemini", choices=["gemini", "claude"])
    parser.add_argument("--skip-llm", action="store_true", help="LLM 없이 필터만으로 근사")
    args = parser.parse_args(argv)

    gt_items = _load_ground_truth()
    if not gt_items:
        print("정답 세트가 비어있다. eval/pick_labeling_candidates.py 로 후보를 뽑고 라벨링하라.")
        return 2

    pos = sum(1 for x in gt_items if x["should_include"] is True)
    neg = sum(1 for x in gt_items if x["should_include"] is False)
    total = pos + neg
    print(f"라벨된 정답 세트: 총 {total}건 (양성 {pos} / 음성 {neg})")
    warnings: list[str] = []
    if total < MIN_SAMPLE:
        warnings.append(f"표본 부족: {total} < 최소 권장 {MIN_SAMPLE}. 아래 결과는 신뢰도 낮음.")
    if pos < MIN_POS:
        warnings.append(f"양성 표본 부족: {pos} < {MIN_POS}. Recall 신뢰도 낮음.")
    if neg < MIN_NEG:
        warnings.append(f"음성 표본 부족: {neg} < {MIN_NEG}. Precision 신뢰도 낮음.")
    for w in warnings:
        print(f"  ⚠  {w}")

    truth_index = _lookup_index(gt_items)

    print(f"\n수집 시작 (source=public_job, max_items={args.max_items})")
    collector = PublicJobCollector()
    raws = collector.fetch(max_items=args.max_items)
    normalized = normalize_all(raws)
    from datetime import datetime
    today = datetime.now().strftime("%Y-%m-%d")
    active = [j for j in normalized if not j.deadline or j.deadline >= today]
    unique, _ = dedup(active)

    # 라벨된 항목이 수집 결과에 포함되어야 유의미. 없으면 알림
    normalized_ids = {(j.source, j.source_id) for j in unique}
    missing_ids = [k for k in truth_index if k not in normalized_ids]
    if missing_ids:
        print(f"  ⚠  정답 세트 {len(missing_ids)}건이 이번 수집에 없음 (마감·페이지네이션). "
              f"--max-items를 늘리거나 진행 중인 최근 데이터로 다시 라벨링 필요.")

    kf = KeywordFilter()
    fr_list = kf.classify_all(unique)

    judge = None
    if not args.skip_llm:
        judge = LLMJudge(provider=args.provider)

    print("\n[모드 A] ACCEPT 자동통과, AMBIGUOUS만 LLM")
    pred_a, llm_calls_a = _mode_a_predict(fr_list, judge)
    m_a, missed_a, over_a = _score(pred_a, truth_index, source="public_job")

    print("[모드 B] hard/experience/region 외 전부 LLM")
    pred_b, llm_calls_b = _mode_b_predict(fr_list, judge)
    m_b, missed_b, over_b = _score(pred_b, truth_index, source="public_job")

    # 표 출력 직전에 경고를 다시 표시 (결과 해석 오도 방지)
    if warnings:
        print("\n" + "═" * 60)
        print("⚠  결과 해석 주의")
        for w in warnings:
            print(f"  - {w}")
        print("═" * 60)

    # 표
    print("\n┌────────────┬─────────┬─────────┐")
    print("│ 지표       │ 모드 A  │ 모드 B  │")
    print("├────────────┼─────────┼─────────┤")
    print(f"│ TP         │ {m_a.tp:>7} │ {m_b.tp:>7} │")
    print(f"│ FP         │ {m_a.fp:>7} │ {m_b.fp:>7} │")
    print(f"│ TN         │ {m_a.tn:>7} │ {m_b.tn:>7} │")
    print(f"│ FN         │ {m_a.fn:>7} │ {m_b.fn:>7} │")
    print(f"│ Precision  │ {m_a.precision:>7.3f} │ {m_b.precision:>7.3f} │")
    print(f"│ Recall     │ {m_a.recall:>7.3f} │ {m_b.recall:>7.3f} │")
    print(f"│ F1         │ {m_a.f1:>7.3f} │ {m_b.f1:>7.3f} │")
    print(f"│ LLM 호출   │ {llm_calls_a:>7} │ {llm_calls_b:>7} │")
    print("└────────────┴─────────┴─────────┘")

    def _dump(title: str, items: list[dict]) -> None:
        print(f"\n[{title}] ({len(items)}건)")
        for it in items[:20]:
            print(f"  - [{it.get('location','?')}] {it['title'][:70]} "
                  f"(bucket={it.get('bucket','?')})")
        if len(items) > 20:
            print(f"  ... 외 {len(items) - 20}건")

    _dump("모드 A 미검출 (양성인데 놓침)", missed_a)
    _dump("모드 A 과검출 (음성인데 통과)", over_a)
    _dump("모드 B 미검출 (양성인데 놓침)", missed_b)
    _dump("모드 B 과검출 (음성인데 통과)", over_b)

    return 0


if __name__ == "__main__":
    sys.exit(main())
