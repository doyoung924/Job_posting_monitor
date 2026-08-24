# Job Posting Monitor

제조업 AI/CV 직군 채용 공고를 매일 자동 수집·필터·판정·리포트하는 개인용 도구.

이 저장소는 결과물뿐 아니라 **왜 그 선택을 했는가**와 **무엇이 안 됐는가**를 함께 기록한다.
판단은 [DECISIONS.md](./DECISIONS.md), 한계는 [LIMITATIONS.md](./LIMITATIONS.md) 참고.

---

## 무엇을 만들었나

### 파이프라인 구조
```
Collector → Normalizer → Dedup → KeywordFilter → LLMJudge → Storage → Reporter
```

- **Collector**: 소스별로 분리 (`src/collectors/`). 결과는 공통 스키마 `NormalizedJob`으로 정규화.
- **KeywordFilter**: 3분류(ACCEPT / REJECT / AMBIGUOUS). ACCEPT는 LLM 스킵, AMBIGUOUS만 LLM 판정 → 비용 최소화.
- **LLMJudge**: provider 교체 가능 구조 (`gemini` / `claude`). 응답 스키마는 provider와 무관하게 통일.
- **Storage**: 이전 실행과 비교해 신규 공고만 추림.
- **Reporter**: 마크다운 3종 (`accepted-YYYY-MM-DD.md` / `ambiguous-YYYY-MM-DD.md` / `rejected-YYYY-MM-DD.md`).

REJECT된 공고도 사유(`hard_negative` / `experience_negative` / `region_mismatch` / `no_match`)와 함께 별도로 기록해, 미검출(놓친 공고) 발생 시 원인 추적이 가능하다. → 참고: [DECISIONS D-10](./DECISIONS.md)

### 소스
| 소스 | 상태 | 비고 |
|---|---|---|
| 공공기관 채용정보 API (data.go.kr 15125273) | **연동 완료** | 자동승인, 즉시 사용 가능 |
| 사람인 Open API | 승인 대기 | 실제 커버리지의 주력이 될 예정 |
| 워크넷 공채속보 API | 승인 대기 | 공공기관·공채기업 보완용 |

**제외한 소스와 사유** (약관 조항 포함, 자세한 내용은 [DECISIONS D-01](./DECISIONS.md) · [LIMITATIONS L-06](./LIMITATIONS.md)):
- 잡코리아: 개인회원 약관 제18조 제④항 (얻은 정보의 사전동의 없는 복사·복제 금지)
- 원티드: 개인회원 약관 제19조 제7항 (매크로·봇·스파이더·스크래퍼 명시적 금지)
- 점핏: 공식 API 미제공 + 사람인 계열 약관 준용 가능성
- 대기업 자체 채용 페이지: 대부분 자동수집 조항 확인 불가 또는 봇 차단

---

## 핵심 수치

### 소스 성격 확정 — 전수 검증
공공기관 채용정보 API 전체 **113,093건**을 훑어 이 소스에 목표 직무(제조 AI/CV/스마트팩토리) 공고가 사실상 없음을 확정했다.
- 표본(1,000건) 경계선 케이스 6건 vs 전수(113k) 경계선 케이스 6건 → **표본 추출 문제가 아니라 소스의 성격**.
- 결론: 공공기관 API는 **파이프라인 검증용**으로만 사용, 실제 매칭은 사람인 승인 후 착수. → 참고: [DECISIONS D-04, D-12](./DECISIONS.md)

### 파이프라인 실측 (1,000건 표본, 진행 중 374건 기준)
```
수집: 1000 → 진행 중: 374
필터 REJECT: 372 = hard_negative 165 + region_mismatch 92 + no_match 115
필터 AMBIGUOUS: 2 (LLM 판정 대상)
필터 ACCEPT: 0
최종 ACCEPT: 1 (LLM 판정 후)
```
AMBIGUOUS 2건은 정확히 사용자가 예로 든 "AI라고 적혔지만 정책 연구" · "AI 로봇 개발이지만 제조 도메인 키워드 미매칭" 케이스가 잡힘 → 필터 경계 설계 의도대로 작동.

### 필터 모드 A/B 비교 (라벨링 23건, 양성 1 / 음성 22)
| 지표 | 모드 A (3분류) | 모드 B (REJECT만) |
|---|---|---|
| Precision / Recall / F1 | 1.000 / 1.000 / 1.000 | 0.000 / 0.000 / 0.000 |
| LLM 호출 수 | 2 | 117 |

- **LLM 호출 약 60배 차이** → 모드 A(3분류) 채택. → 참고: [DECISIONS D-14](./DECISIONS.md)
- 표본 부족(23건 < 최소 권장 30건, 양성 1건 < 10건)으로 정확도 우위 주장은 유보. 사람인 API 승인 후 트랙 B에서 재측정.

### 비재현성 발견
동일 공고("한전KDN 대전 AI 로봇 R&D")를 필터 모드 A와 B가 각각 Gemini에 판정 요청 → **A는 accept, B는 reject**로 갈림.
- 동일 프롬프트·동일 세션·`temperature=0` 설정에서도 판정이 달라짐.
- Gemini API가 완전한 결정론성을 보장하지 않는 것으로 보임.
- 대응 방안(fingerprint 캐싱 → n-vote → provider 스위치) 우선순위는 [LIMITATIONS L-09](./LIMITATIONS.md)에 기록.

---

## 판단 기록 · 한계

- [DECISIONS.md](./DECISIONS.md) — 소스 선정·필터 설계·LLM provider·검증 방식 등 **결정 14건** (D-01 ~ D-14).
  각 항목: 결정 · 대안 · 이유 · 결과 (측정값 있으면 수치로) 형식.
- [LIMITATIONS.md](./LIMITATIONS.md) — 미해결·잘 안 된 것 · 다음에 고칠 것 **9건** (L-01 ~ L-09).
  숨기지 않고 그대로 적음.

---

## 사용

### 설치
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 환경 변수 (`.env`)
```
PUBLIC_JOB_API_KEY=<공공데이터포털 인증키>
GEMINI_API_KEY=<Google AI Studio 발급 키>
# ANTHROPIC_API_KEY=<선택: Claude 사용 시>
```

### 실행
```bash
# 기본: 공공기관 API + Gemini 판정
python -m src.main collect

# 필터까지만 (LLM 호출 없음)
python -m src.main collect --dry-run

# 수집 규모 제한 (개발용)
python -m src.main collect --max-items 500

# 판정 provider 변경
python -m src.main collect --provider claude
```

결과는 `output/YYYY-MM-DD.md`, `output/ambiguous-YYYY-MM-DD.md`, `output/rejected-YYYY-MM-DD.md`로 저장.

### 검증 (트랙 A: 파이프라인 정확성)
```bash
# 라벨링 후보 뽑기 (경계선 케이스만)
python -m eval.pick_labeling_candidates

# 사용자가 eval/ground_truth.yaml 수동 라벨링

# A/B 필터 모드 비교 측정
python -m eval.measure --max-items 1000
```

---

## 승인 후 확장

사람인·워크넷 API가 승인되면 **collector 파일 1개 추가만으로 끝난다.**

- `src/collectors/saramin.py` 추가 → `main.py`의 collector 레지스트리에 등록
- `NormalizedJob` 공통 스키마 재사용 → 뒷단(dedup·필터·판정·출력)은 **일체 변경 없음**
- 이 구조 덕분에 소스 수가 늘어도 유지보수 부담은 소스 수와 무관하게 유지됨. → 참고: [DECISIONS D-05](./DECISIONS.md)

승인이 실패할 경우의 대안은 [LIMITATIONS.md](./LIMITATIONS.md)의 후속 계획 절과 별도 정리에 담아둔다 (사람인 이메일 알림 IMAP 파싱을 1순위로 검토).

---

## 디렉터리 구조

```
Job_posting_monitor/
├── DECISIONS.md          # 판단 기록 (14건)
├── LIMITATIONS.md        # 한계·미해결 (9건)
├── README.md
├── requirements.txt
├── .env                  # (gitignore) API 키
├── config/
│   └── keywords.yaml     # 키워드 규칙·지역·경력 조건
├── src/
│   ├── main.py           # 파이프라인 오케스트레이션 (CLI 진입점)
│   ├── models.py         # NormalizedJob / FilterResult / JudgedJob 스키마
│   ├── config.py         # 설정 로드
│   ├── normalizer.py     # 소스 응답 → NormalizedJob
│   ├── dedup.py          # fingerprint 기반 중복 제거
│   ├── keyword_filter.py # 3분류 필터 (ACCEPT/REJECT/AMBIGUOUS)
│   ├── llm_judge.py      # provider 무관 판정 인터페이스
│   ├── storage.py        # state 관리 (신규 공고 판별)
│   ├── reporter.py       # 마크다운 리포트 3종
│   ├── collectors/
│   │   ├── base.py
│   │   └── public_job.py # 공공기관 채용정보 API 연동
│   └── llm/
│       ├── base.py
│       ├── gemini.py     # Google Gemini
│       └── claude.py     # Anthropic Claude (대체 provider)
├── eval/
│   ├── ground_truth.yaml           # 트랙 A 정답 세트 (23건)
│   ├── pick_labeling_candidates.py # 경계선 케이스 추출
│   └── measure.py                  # A/B 모드 P/R/F1 · LLM 호출 수 측정
├── output/               # (gitignore) 일별 리포트
├── judgements/           # (gitignore) LLM 판정 원본 (provider 비교용)
└── state/                # (gitignore) 신규 판별용 상태
```
