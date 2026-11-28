# CHANGELOG

형식: `버전 — 날짜 — 변경 내용(이유) — 영향 받은 모듈`

## v1.2.0 — 2026-11-28 — 다른 계정 조회수 분석 + 내 게시물 없이 다른 계정만 분석 (v1.1.2 → v1.2.0)

요청: "다른 사람 게시물 조회수 분석". v1.1.2는 경쟁 계정에서 좋아요·댓글만 받아(조회수 미요청) 참여 기준으로만 분석했고,
내 게시물이 0개면 경쟁 계정 단계 전에 분석이 멈췄다.

### 수집 — `sources/graph_api.py::fetch_competitors`
- business_discovery 게시물 필드에 `view_count` 추가 → 표준 스키마 `views`로 저장(`_media_to_row`).
- 필드 거부(code 100) 시 `with_views → no_views → basic` 순으로 한 단계씩 줄여 재요청(`event=bd_fields_fallback`).
  줄인 단계는 이후 계정에도 적용(필드 지원은 API 수준 — 계정마다 실패 호출 반복 방지).
- 인스타그램 로그인 토큰(graph.instagram.com) 또는 `nonexisting field (business_discovery)` 응답이면
  `BusinessDiscoveryUnavailable`로 즉시 중단 + 페이스북 로그인 토큰 발급 안내(이전: 필드만 바꿔 3회 재시도 후
  "개인 계정 불가"라는 틀린 안내). 인스타그램 로그인 토큰은 API 호출 0회로 중단.
- 계정별 `views_coverage`·포맷별 조회수 제공 비율·중앙 조회수 로그, `accounts.json`에 `media_fields`·`views_coverage` 기록.

### 분석 — `features.py`, `analysis.py`, `validate.py`
- `build_features(..., exposure_source=)`: 노출 지표 강제 지정(경쟁 계정은 조회수가 하나라도 있으면 `views`). 잘못된 값은 ValueError.
- `add_engagement_index()`: 좋아요+댓글 '평소 대비' 지수 `log2_eng` — 조회수 지수와 같은 과거 전용 기준선(shift(1)).
- 경쟁 계정 목표 지표 2개: `views`(조회수 지수, 주 지표) + `engagement`(참여 지수). 조회수 없는 게시물은 views에서만 빠짐.
  조회수가 일부 포맷에만 있으면 `event=views_missing_formats` 경고. 내 계정 목표 목록(`OBJECTIVES`)은 그대로.
- 계정 비교표에 중앙 조회수·조회/팔로워·참여/조회·조회수 제공 비율 추가, 포맷별 성과표 추가.
- ⚠️ 정의 변경(정확성): 계정 비교표의 중앙값(참여·조회수)을 **성숙(게시 7일 이상) 게시물로만** 계산.
  이전엔 집계 중인 최근 게시물까지 포함해 중앙값이 낮게 나올 수 있었다. 게시물 수·주당 게시는 전체 기준 유지.
- 검증: 경쟁 계정 조회수 커버리지 안내(`competitor_no_views` / `competitor_partial_views`),
  `views_below_likes`(조회수 < 좋아요 이상치) 검사 추가.

### 경쟁 계정 전용 실행 — `pipeline.py`, `cli.py`, `report/html_report.py`
- `analyze-competitors` 명령 / `run_competitor_pipeline()`: `<data>/competitors`만으로 리포트 생성(내 게시물 0개 가능).
  출력 `report.html`, `report.md`, `competitors.json`, `tables/competitor_*.csv`.
- `analyze`가 내 게시물 0개로 실패할 때 경쟁 계정 데이터가 있으면 `analyze-competitors` 사용 안내.
- `benchmark`: 수집 계정 0개면 기존 데이터를 덮어쓰지 않고 종료 코드 1. 조회수 포함 게시물 수 출력.
- 리포트 경쟁 계정 섹션: 조회수/참여 요인 각각, 포맷별 성과, 해석 주의(view_count = 유료+오가닉, 페이스북 교차 게시 합산).
- 데모(`sources/demo.py`): 경쟁 계정에 공개 조회수 포함(API와 동일). 난수 순서 불변 → 내 계정 데모 데이터 동일.

### 변경 전후 비교 (데모, seed 42, 기준 시각 2026-10-15 09:00 UTC)
- 내 계정: 요인 검정 265행·추천 23개 **완전 일치**, `examples/sample_report.md`는 버전 표기 1줄만 다름.
- 경쟁 계정(246개 게시물): v1.1.2 참여 기준 → v1.2.0 조회수 기준 주 지표 추가.
  조회수 요인(강한 근거): 릴스 ×1.77, 캐러셀 ×0.77, 단일 사진 ×0.63, 해시태그 16개+ ×0.71 — 심어둔 효과와 방향 일치.
  참여 지수 배수는 v1.1.2와 동일(최대 차이 0), CI는 부트스트랩 난수 키에 목표 이름이 들어가 소폭 다름.
- 실행 시간(전체 데모 파이프라인, 3회 중앙값): 3.41초 → 3.74초(경쟁 계정 조회수 목표 추가분), 조회수 없는 데이터는 3.32초.
  `analyze-competitors` 단독 1.4초.
- 테스트 56개 → 73개(`tests/test_competitors.py` 17개).

### 미변경
- 실행기(`runner/run.py`)·워크플로: 그대로. api 소스에서 내 게시물이 0개면 여전히 analyze 단계에서 실패한다
  (경쟁 계정 전용 실행을 실행기에 연결하는 것은 후속 작업).

## v1.1.2 — 2026-10-15 — 토큰 하나만으로 API 연결 (v1.1.1 → v1.1.2)

문제: 가장 쉬운 '인스타그램 로그인' 방식 토큰은 `graph.instagram.com`을 써야 하는데 Actions는 기본값
`graph.facebook.com`으로 요청 → 실패. 또 `IG_USER_ID` Secret이 비어 있으면 실행기가 중단.
- `graph_api.connect()`: 호스트 = 명시값(--host/설정) > 토큰 접두어(`IG…`→instagram, `EAA…`→facebook) > 기본값.
  명시하지 않았으면 토큰 오류(190) 시 다른 호스트로 1회 재시도. 접속 결과를 `event=connected`로 기록.
- `graph_api.discover_ig_user_id()`: `IG_USER_ID` 미지정 시 인스타그램 로그인은 `me`, 페이스북 로그인은
  `me/accounts`에서 연결된 인스타 비즈니스 계정 ID 자동 탐색(여러 개면 경고 후 첫 번째).
- 토큰 만료(190) 시 `connect_failed` 로그에 "재발급 후 Secrets 갱신" 안내. CLI는 API 오류도 정상 종료 코드 1로 처리.
- 실행기 v1.0.1: api 소스는 `IG_ACCESS_TOKEN`만 필수, 경쟁 계정 수집 실패는 경고 후 분석 계속.
- README: 토큰 발급 절차(두 방식) 상세화. 테스트 5개 추가(총 56개).

## v1.1.1 — 2026-10-15 — ⚠️ 위험 관련 기본값 변경: 공개 저장소 결과 업로드 허용 (v1.1.0 → v1.1.1)

- 저장소 소유자가 "공개 감수"를 결정 → `analyze.yml`의 `ALLOW_PUBLIC_RESULTS` 기본값을 `true`로 변경
  (이전: 변수 미설정 시 공개 저장소에 실제 계정 데이터 결과 업로드 차단).
  되돌리기: Settings → Secrets and variables → Actions → Variables에 `ALLOW_PUBLIC_RESULTS=false`.
- 실행기(`runner/run.py`) 자체의 안전 기본값(차단)은 그대로 — 워크플로에서만 허용 플래그를 넘긴다.
  실행 시 `event=public_results_allowed` 경고 로그로 매번 기록된다.
- 공개 저장소 Actions 로그에 실제 데이터 분석 출력을 노출하지 않는 동작은 유지.

## v1.1.0 — 2026-10-15 — GitHub 실행 구조: 코드는 GitHub에서 받아 실행, 결과는 GitHub에 업로드 (v1.0.0 → v1.1.0)

요청: "분석 코드는 깃허브에 두고, 실행 코드는 그걸 받아서 실행하고, 결과는 깃허브에 올리도록".

### 추가
- `runner/run.py` (실행기 v1.0.0, 표준 라이브러리 + git만 사용)
  - FETCH_CODE: `--code-repo`/`--code-ref`(브랜치·태그·커밋)로 분석 코드를 매 실행마다 GitHub에서 받음, 커밋 SHA·버전 기록
  - INSTALL: 가상환경(기본)/시스템/생략, requirements 해시가 같으면 재설치 생략(2회차 실행 20.3s → 2.3s)
  - DATA: 소스 자동 결정(api → inputs/ CSV → demo), CSV 기준 시각 = 업로드 커밋 시각, **공개 결과 저장소 차단**
  - ANALYZE: 받아온 코드로 `python -m insta_analyzer` 실행(공개 저장소 Actions에서 실제 데이터면 출력 비공개)
  - PUBLISH: `results` 브랜치에 `reports/<계정>/latest|history/<실행ID>`, `runs.csv`, 인덱스 README 커밋·푸시,
    충돌 시 최신 상태 재적용 재시도(2·4·8·16초), 실패 실행은 기록만 남기고 latest 유지, 보관 개수 제한(`--keep`)
  - 실행 기록 `run.json`: 코드 저장소/ref/SHA, 데이터 소스, 기준 시각, 입력 파일 해시, 환경(파이썬·pandas·numpy), 단계별 소요 시간
  - 비밀값(GITHUB_TOKEN·RESULTS_TOKEN·IG_ACCESS_TOKEN, git 인증 헤더) 로그·기록 마스킹
- `.github/workflows/analyze.yml`: 수동 실행(소스·코드 버전·경쟁 계정 입력), 매주 월 08:53 KST, `inputs/**.csv` 업로드 시 자동 실행,
  동시 실행 직렬화, API 응답 캐시 유지(actions/cache), 입력값은 환경변수로 전달(스크립트 주입 방지)
- 예약 실행에서 데이터 소스(토큰·CSV)가 없으면 합성 데이터 결과를 쌓지 않고 건너뜀(`--skip-auto-demo`)
- `inputs/README.md`: CSV 업로드 안내 + 공개 저장소 경고
- 테스트 9개(`tests/test_runner.py` 8개, `--as-of` 오프셋 1개) → 총 51개

### 변경
- `cli.py`: `INSTA_CACHE_DIR` 환경변수로 API 캐시 위치 지정(실행기의 영구 캐시 폴더), `import-csv --as-of`가
  시간대 오프셋(`...+00:00`)을 존중(이전: 항상 설정 시간대로 해석 → 실행기 연동 시 9시간 오차 가능)
- `.gitignore`: `config.toml`을 커밋 가능하게(Actions 실행에 필요, 비밀값 없음), `.insta_runner/` 제외
- `tests.yml`: `results` 브랜치·`inputs/` 변경에는 테스트 미실행

## v1.0.0 — 2026-10-15 — 최초 릴리스 (v0.0.0 빈 저장소 → v1.0.0)

### 추가
- **데이터 소스** (`sources/`)
  - `graph_api.py`: 공식 Instagram Graph API 수집기. 적응형 지표 요청(지원 안 되는 지표 자동 학습·기록),
    구버전 지표(`plays`/`impressions`) 대체, 지수 백오프 재시도, 사용량 헤더 감시, 확정 인사이트 디스크 캐시,
    토큰 마스킹, `business_discovery` 경쟁 계정 수집, `follower_count`/`online_followers` 계정 인사이트.
  - `csv_import.py`: Meta Business Suite 내보내기/수동 CSV. 한글·영문 별칭, 별칭 우선순위('Publish time' > 'Date'),
    CP949/UTF-8/UTF-16 자동 판별, `1.2만`/`3.4K` 숫자 파싱, 다중 파일 병합·중복 제거, 시간대 변환.
  - `demo.py`: 정답(효과)이 심어진 재현 가능한 합성 데이터 + 경쟁 계정 3개.
- **검증** (`validate.py`): 중복 ID, 시각 결측/미래, 음수 지표, 커버리지, views<reach, 장기 공백, 동일 분 게시.
- **피처** (`features.py`, `text.py`): 과거 전용 기준선 성과지수(룩어헤드 방지), 미성숙 게시물 제외, 시간대 변환,
  훅 7종·CTA 5종 판별, 해시태그·멘션·이모지, 말뭉치 기반 조사 분리 키워드, 게시 간격, 도달 대비 비율.
- **통계** (`stats.py`): Mann-Whitney U, Spearman, BH-FDR, 부트스트랩 CI, 경험적 베이즈 축소, 근거 수준 분류.
- **분석** (`analysis.py`): 5개 목표(조회수·팔로워 획득·팔로우 전환율·공유율·저장율) 요인 검정, 포맷 표,
  요일×시간대 + 가산 축소추정 슬롯, 팔로워 접속 시간, 해시태그/키워드 표, 주제 쿼드런트, 게시 빈도, 바이럴 프로필,
  경쟁 계정 풀링 분석.
- **모델** (`model.py`): 0/1 피처 릿지 회귀 + 확장 창 워크포워드 검증(폴드 날짜 로그) + 부트스트랩 계수 안정성 +
  초안 점수화·what-if.
- **추천** (`recommend.py`): 근거 배지·모델 확인·트레이드오프 표시 추천, 실험 제안(A/B 확인 포함), 2주 콘텐츠 플랜.
- **리포트** (`report/`): 단일 파일 HTML(인라인 SVG, 라이트/다크 테마, 모바일 대응) + Markdown + CSV 표.
- **CLI** (`cli.py`): `demo`, `import-csv`, `fetch`, `benchmark`, `analyze`, `score`.
- 테스트 42개, GitHub Actions CI(Python 3.10/3.12/3.13).

### 개발 중 발견·수정한 문제 (출시 전)
- 릿지 절편이 부분 표본(alpha 선택·부트스트랩)에서 편향 → 내부 중심화로 수정 (`model.ridge_fit`).
  결과: 조회수 모델 워크포워드 통과율 개선(8/8 시드).
- 0/1 피처 표준화가 희귀 레벨(예: 새벽 3개 게시물)의 벌점을 약화 → 0/1 피처는 중심화만 (`model.fit_spec`).
- 게시물 나이를 모델 피처로 넣으면 워크포워드에서 외삽 발생 → 제거 (`model._numeric_cols`).
- CSV 병합 시 캡션 인코딩 차이로 중복 제거 실패 → 퍼머링크 또는 (계정+게시 분) 키 사용 (`csv_import.normalize_csv`).
- 주제 미설정 시 일반 단어가 자동 주제로 선택 → 해시태그 기반 + 검정(p<0.1) 통과 주제만 플랜/추천에 사용
  (`analysis.topic_table`, `recommend`).
