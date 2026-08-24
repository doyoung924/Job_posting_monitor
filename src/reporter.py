"""
src/reporter.py
- 최종 결과를 Markdown 리포트로 출력.
- 출력 파일 3종:
    output/YYYY-MM-DD.md               → 신규 accept 공고 리스트 (사용자가 매일 볼 파일)
    output/ambiguous-YYYY-MM-DD.md     → LLM이 판정한 애매 케이스 (판정 이유 확인용)
    output/rejected-YYYY-MM-DD.md      → REJECT된 모든 공고 + 사유 (미검출 원인 추적용, D-10)
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.config import OUTPUT_DIR
from src.models import JudgedJob


def _fmt_job_row(j: JudgedJob) -> str:
    """공고 한 건을 Markdown 항목으로 포맷."""
    return (
        f"- **{j.job.title}**\n"
        f"  - 회사: {j.job.company} | 지역: {j.job.location or '(미상)'}"
        f" | 경력: {j.job.experience or '(미상)'}\n"
        f"  - 직종: {j.job.job_category or '(미상)'}"
        f" | 공고: {j.job.posted_at or '?'} ~ {j.job.deadline or '?'}\n"
        f"  - 판정: `{j.verdict}` (신뢰도 {j.confidence:.2f}, 출처 {j.source_of_verdict})\n"
        f"  - 이유: {j.reason}\n"
        f"  - 링크: {j.job.url or '(없음)'}\n"
    )


def write_accepted_report(new_accepted: list[JudgedJob],
                          *, run_date: str | None = None,
                          total_accepted: int | None = None,
                          stats: dict | None = None) -> Path:
    """신규 accept 공고 리포트."""
    run_date = run_date or datetime.now().strftime("%Y-%m-%d")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"{run_date}.md"

    lines = [f"# 채용 공고 리포트 — {run_date}\n"]
    if stats:
        lines.append("## 실행 통계\n")
        for k, v in stats.items():
            lines.append(f"- {k}: {v}")
        lines.append("")
    lines.append(f"## 신규 accept 공고 ({len(new_accepted)}건)\n")
    if total_accepted is not None and total_accepted != len(new_accepted):
        lines.append(
            f"> 참고: 이번 실행에서 accept 판정된 전체는 {total_accepted}건, "
            f"이전 실행에 없던 신규는 {len(new_accepted)}건.\n"
        )
    if not new_accepted:
        lines.append("_신규 accept 공고 없음._\n")
    else:
        for j in new_accepted:
            lines.append(_fmt_job_row(j))

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_ambiguous_report(judged_by_llm: list[JudgedJob],
                           *, run_date: str | None = None) -> Path:
    """LLM이 판정한 애매 케이스 리포트 (accept/reject 모두)."""
    run_date = run_date or datetime.now().strftime("%Y-%m-%d")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"ambiguous-{run_date}.md"

    lines = [
        f"# LLM 판정 리스트 (AMBIGUOUS) — {run_date}\n",
        "키워드 필터에서 AMBIGUOUS로 분류되어 LLM에 넘겨진 공고들이다.\n"
        "판정이 이상하다면 config/keywords.yaml 을 조정하거나 config/decisions.yaml 에 규칙을 추가한다.\n",
    ]
    if not judged_by_llm:
        lines.append("\n_LLM 판정으로 넘어간 공고 없음._\n")
    else:
        lines.append(f"\n## 총 {len(judged_by_llm)}건 (accept {sum(1 for x in judged_by_llm if x.verdict=='accept')}건 / reject {sum(1 for x in judged_by_llm if x.verdict=='reject')}건)\n")
        for j in judged_by_llm:
            lines.append(_fmt_job_row(j))

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_rejected_report(rejected_by_filter: list[JudgedJob],
                          *, run_date: str | None = None) -> Path:
    """REJECT된 공고 리포트 (사유별 그룹핑). D-10."""
    run_date = run_date or datetime.now().strftime("%Y-%m-%d")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"rejected-{run_date}.md"

    # 사유별 그룹핑 (reason 문자열의 접두 기반)
    groups: dict[str, list[JudgedJob]] = {
        "hard_negative": [],
        "experience_negative": [],
        "region_mismatch": [],
        "no_match": [],
    }
    for j in rejected_by_filter:
        r = j.reason
        if r.startswith("hard_negative"):
            groups["hard_negative"].append(j)
        elif r.startswith("experience_negative"):
            groups["experience_negative"].append(j)
        elif r.startswith("지역 조건 불일치"):
            groups["region_mismatch"].append(j)
        else:
            groups["no_match"].append(j)

    lines = [
        f"# REJECT 공고 리스트 — {run_date}\n",
        "필터에서 걸러진 공고들과 사유. 미검출(놓친 공고)이 있다면 여기서 원인을 확인한다.\n",
    ]
    total = sum(len(v) for v in groups.values())
    lines.append(f"\n## 총 {total}건 REJECT\n")
    for reason, items in groups.items():
        lines.append(f"\n### {reason} ({len(items)}건)\n")
        if not items:
            lines.append("_없음._\n")
            continue
        for j in items:
            # 사유 트래킹이 목적이라 정보를 최소화 (링크·매치 단어 위주)
            lines.append(
                f"- [{j.job.location or '?'}][{j.job.experience or '?'}] "
                f"**{j.job.title}** — {j.job.company}\n"
                f"  - 사유: {j.reason}\n"
                f"  - 링크: {j.job.url or '(없음)'}\n"
            )

    path.write_text("\n".join(lines), encoding="utf-8")
    return path
