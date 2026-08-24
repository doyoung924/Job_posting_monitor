"""
src/main.py
- 파이프라인 오케스트레이션. CLI 진입점.
- 흐름:
    Collector.fetch → normalize → dedup → KeywordFilter → LLMJudge → Storage → Reporter

사용 예:
    python -m src.main collect                      # 기본: public_job + gemini, 전체 수집
    python -m src.main collect --max-items 500      # 개발 중 소량 수집
    python -m src.main collect --dry-run            # LLM 호출 없이 필터까지만
    python -m src.main collect --provider claude    # Claude로 판정
    python -m src.main collect --source public_job  # 소스 지정 (현재는 이것뿐)
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from src.collectors.public_job import PublicJobCollector
from src.config import ensure_dirs
from src.dedup import dedup
from src.keyword_filter import KeywordFilter
from src.llm_judge import LLMJudge
from src.models import JudgedJob
from src.normalizer import normalize_all
from src.reporter import (
    write_accepted_report,
    write_ambiguous_report,
    write_rejected_report,
)
from src.storage import Storage


# ─────────────────────────────────────────────────────────────
# collector 레지스트리. 소스가 늘어나면 여기에 등록.
# ─────────────────────────────────────────────────────────────
def _build_collector(source: str):
    if source == "public_job":
        return PublicJobCollector()
    # if source == "saramin": return SaraminCollector()  # 승인 후
    raise ValueError(f"등록되지 않은 source: {source}")


def cmd_collect(args: argparse.Namespace) -> int:
    ensure_dirs()
    run_date = args.date or datetime.now().strftime("%Y-%m-%d")

    # 1) 수집
    print(f"[1/6] 수집 시작 (source={args.source}, max_items={args.max_items})")
    collector = _build_collector(args.source)
    raw_jobs = collector.fetch(max_items=args.max_items)
    print(f"      → 수집: {len(raw_jobs)}건")

    # 2) 정규화
    print("[2/6] 정규화")
    normalized = normalize_all(raw_jobs)

    # 3) 진행 중만 필터 (마감 지난 것 제외)
    today = datetime.now().strftime("%Y-%m-%d")
    active = [j for j in normalized if not j.deadline or j.deadline >= today]
    print(f"      → 진행 중: {len(active)}건 (마감 지난 {len(normalized) - len(active)}건 제외)")

    # 4) 중복 제거
    unique, dropped = dedup(active)
    print(f"[3/6] 중복 제거: {len(unique)}건 (중복 {dropped}건 제거)")

    # 5) 키워드 필터
    print("[4/6] 키워드 필터")
    kf = KeywordFilter()
    filter_results = kf.classify_all(unique)
    counts = {"accept": 0, "reject": 0, "ambiguous": 0}
    for fr in filter_results:
        counts[fr.verdict] += 1
    print(f"      → accept {counts['accept']} / reject {counts['reject']} / ambiguous {counts['ambiguous']}")

    # 6) LLM 판정 (dry-run이면 스킵). dry-run에서는 ambiguous를 별도 리스트로 보관.
    if args.dry_run:
        print("[5/6] LLM 판정 스킵 (--dry-run)")
        accepted: list[JudgedJob] = []
        rejected_by_filter: list[JudgedJob] = []
        judged_by_llm: list[JudgedJob] = []  # ambiguous는 여기 담아 ambiguous 리포트로 출력
        for fr in filter_results:
            jj = JudgedJob(
                job=fr.job,
                verdict="accept" if fr.verdict == "accept" else "reject",
                confidence=1.0,
                reason=fr.reason_text(),
                source_of_verdict="keyword_accept",
            )
            if fr.verdict == "accept":
                accepted.append(jj)
            elif fr.verdict == "reject":
                rejected_by_filter.append(jj)
            else:  # ambiguous → LLM 미실행 상태로 표시
                jj.verdict = "reject"  # 최종 verdict는 보수적으로 reject 처리
                jj.reason = f"AMBIGUOUS (dry-run, LLM 미판정) — {fr.reason_text()}"
                jj.source_of_verdict = "keyword_accept"
                judged_by_llm.append(jj)
    else:
        print(f"[5/6] LLM 판정 (provider={args.provider}, ambiguous {counts['ambiguous']}건)")
        judge = LLMJudge(provider=args.provider)
        accepted, rejected_by_filter, judged_by_llm = judge.judge(
            filter_results, run_date=run_date
        )
        llm_accept = sum(1 for x in judged_by_llm if x.verdict == "accept")
        llm_reject = sum(1 for x in judged_by_llm if x.verdict == "reject")
        print(f"      → LLM accept {llm_accept} / LLM reject {llm_reject}")

    # 7) 상태 비교 (신규만)
    print("[6/6] 이전 실행과 비교 + 리포트 생성")
    storage = Storage()
    new_accepted = storage.diff_and_update(accepted)
    storage.save()
    print(f"      → 이번 accept {len(accepted)}건 중 신규 {len(new_accepted)}건")

    # 8) 리포트
    stats = {
        "수집": len(raw_jobs),
        "진행 중": len(active),
        "중복 제거 후": len(unique),
        "필터 accept": counts["accept"],
        "필터 ambiguous": counts["ambiguous"],
        "필터 reject": counts["reject"],
        "최종 accept": len(accepted),
        "신규 accept": len(new_accepted),
    }
    p1 = write_accepted_report(new_accepted, run_date=run_date,
                                total_accepted=len(accepted), stats=stats)
    p2 = write_ambiguous_report(judged_by_llm, run_date=run_date)
    p3 = write_rejected_report(rejected_by_filter, run_date=run_date)
    print(f"\n리포트:\n  {p1}\n  {p2}\n  {p3}")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="job-monitor")
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect", help="수집→필터→판정→리포트")
    p_collect.add_argument("--source", default="public_job",
                           choices=["public_job"],  # 추후 확장
                           help="데이터 소스")
    p_collect.add_argument("--provider", default="gemini",
                           choices=["gemini", "claude"],
                           help="LLM provider")
    p_collect.add_argument("--max-items", type=int, default=None,
                           help="최대 수집 건수 (None=전체)")
    p_collect.add_argument("--dry-run", action="store_true",
                           help="LLM 호출 없이 필터까지만")
    p_collect.add_argument("--date", default=None,
                           help="리포트 날짜 (기본: 오늘)")
    p_collect.set_defaults(func=cmd_collect)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
