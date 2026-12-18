# DB 모델 설계 계약

## 2026-12-18 로그인 수명 관리

`accounts.0004_login_session`은 LoginSession을 추가한다. UUID PK, user FK(CASCADE),
created_at·last_activity_at·expires_at(인덱스)·revoked_at(nullable)을 저장한다.
User 1:N LoginSession이며 JWT의 sid가 해당 UUID를 가리킨다. 서명된 토큰의 sid도 사용자와 함께 검사한다.
JWT 갱신은 같은 행을 사용하고 최초 expires_at을 변경하지 않는다. 기존 사용자·프로필·공시 테이블은 유지한다.
미사용 30분·최대 8시간은 서버에서 검사하며 자동 GET/Refresh는 last_activity_at을 갱신하지 않는다.
자세한 계약은 [AUTH_API.md](AUTH_API.md)를 따른다.

## 2026-12-14 회원 회사 분석 구현

기존 공시용 9개 모델을 유지하고 benchmark의 0001_initial migration으로 아래 두 테이블을
추가했다. 실제 개발 DB 적용 완료. accounts 프로필과 industry_radar의 vector 확장이 선행한다.

| 모델 | 역할·핵심 저장 | 제약·소유권 |
|---|---|---|
| MemberAnalysis | 프로필/특징/처리 해시, 구조화 사실·quote/문자 범위, 원본 입력 버전(validation), 임베딩·모델·버전, 상태·오류·완료 시각 | (profile, processing_key) unique, 차원 NULL/1536, 본인 프로필 FK CASCADE |
| AIUsageEvent | 사용자·request_key·작업·예약/시도 횟수, 실행 상태·usage/지연·안전 오류 | (user, operation, request_key) unique, running은 사용자당 최대 1개 partial unique |

회원 상태는 running / needs_more_information / ready_for_comparison / failed다.
profile_required/not_started/stale은 API에서 현재 프로필 해시와 결과를 비교해 계산한다.
ready_for_comparison은 자기진술의 기계적 근거 검사 완료이며 공시 사실 승인과 다르다.
프로필 변경 시 이전 분석을 덮어쓰지 않는다. 출처 offset은 validation.source_input의
당시 business_description 기준이다. 현재 입력과 혼동하지 않는다.

AIUsageEvent 상태는 running / succeeded / failed / uncertain이다. 실제 공급자 호출을 시도하기
전에 actual_calls를 올리므로 청구 확정 횟수가 아니다. 예약과 KST 일일 한도는 사용자 행 잠금으로
원자 처리하고 네트워크 호출은 트랜잭션 밖에서 수행한다. 비정상 종료의 running은 자동 해제하지 않는다.
실제 프로세스·usage를 확인하고 복구해야 중복 과금을 피할 수 있다.

recommendation_cache와 response_cache/expires_at은 후속 추천/RAG용 필드이며 현재 기능에서
사용하지 않는다. 대화 이력이나 새 공시 레코드를 만들지 않는다. 상세 필드는
[DBML](ERD.dbml)과 backend/benchmark/models.py가 기준이다.
아래의 ‘모델 미생성·추천 결과 테이블 없음’은 공시 초기 설계의 과거 상태다.

상태: 2026-12-10 통합 범위 사용자 승인. 세부 미정은 OPENAPI_REVIEW에 보존. **모델/마이그레이션 미생성**. 기본 User와 auth/contenttypes 및 기존 vector 확장 마이그레이션은 유지한다. 앱 책임은 [ARCHITECTURE.md](ARCHITECTURE.md), 실행 순서는 [DATA_PIPELINE.md](DATA_PIPELINE.md)를 따른다.

## 1. 최소 모델 구성

Django 기본 User + 도메인 9개 모델(기존 7개+커뮤니티 2개)이다. 별도 추천 결과·대화·근거 인용·모델 카탈로그 테이블은 만들지 않는다. 세션 인증을 위해 승인 후 django.contrib.sessions의 기본 테이블/미들웨어만 추가한다.

```mermaid
erDiagram
    COMPANY ||--o{ BUSINESS_REPORT : files
    BUSINESS_REPORT ||--o{ SOURCE_BLOCK : contains
    BUSINESS_REPORT ||--o{ COMPANY_SNAPSHOT : versions
    COMPANY ||--o{ BUSINESS_CASE : owns
    BUSINESS_CASE ||--o{ CASE_OBSERVATION : observed
    BUSINESS_REPORT ||--o{ CASE_OBSERVATION : supports
    BUSINESS_REPORT ||--o{ DOCUMENT_CHUNK : indexed
    USER o|--o{ COMPANY_SNAPSHOT : reviews
    USER o|--o{ CASE_OBSERVATION : reviews
```

모든 도메인 PK는 BigAutoField, 시간은 timezone-aware datetime(저장 UTC, 표시 KST), 날짜는 DateField다. corp_code/rcept_no는 선행 0을 보존하는 문자열이다. 원문 파일은 data/raw 아래 상대 경로로만 저장하고 응답에 서버 절대 경로를 노출하지 않는다. 물리 삭제 대신 비활성화하며 핵심 FK는 PROTECT로 설계한다.

## 2. 모델별 필드

### User — Django auth, accounts에서 사용

기본 username(unique), password 해시, email(선택), is_active/is_staff, date_joined를 그대로 사용한다. email은 기본 모델에서 unique가 아니므로 이메일 로그인을 제공하지 않는다. 비밀번호 원문 저장 금지. 지금 단계에서 AUTH_USER_MODEL 교체나 기존 auth 마이그레이션 삭제는 없다.

### Company — companies

| 필드 | 타입/제약 | 용도 |
|---|---|---|
| corp_code | Char(8), unique, 숫자 8자리 검증 | 기업 식별 |
| name / stock_code | Char(200) / Char(6), stock는 blank 허용 | 표시·상장 구분 |
| industry_code | Char(16), blank 허용 | 원문 분류코드. 자리수 임의 정규화 금지 |
| profile | JSON object | 영문명·대표자·주소·결산월 등 개황 |
| profile_fetched_at / dart_modified_on | datetime / date nullable | 현재 개황의 관측 시점 |
| is_supported | bool, default false | 분석 대상 여부. 검색과 분석 가능 여부 구분 |

name 검색은 작은 원장 규모에서 icontains와 결과 제한으로 시작한다. 업종의 과거 이력을 저장하지 않으므로 현재 profile을 과거 검색 특징으로 쓰지 않는다.

### BusinessReport — industry_radar

| 필드 | 타입/제약 | 용도 |
|---|---|---|
| company | FK Company | 제출 기업 |
| fiscal_year / period_end | PositiveSmallInteger / Date | 사업연도·결산일. 접수연도와 구분 |
| report_type | Char, MVP A001 | 사업보고서 종류 |
| rcept_no / filed_at | Char(14) unique / datetime | 공시 버전·공개 시점. 일자만 알면 해당 KST 날짜 시작으로 저장하고 precision=date 표시 |
| filed_at_precision | Char(16), date/datetime/unknown | 출처 정밀도 보존. 자정으로 역추정 금지 |
| report_name / is_correction | Char / bool | 원문 제목·정정 여부 |
| supersedes | nullable self FK PROTECT | 확인된 동일 논리 그룹의 이전 버전. 단순 숫자 정렬로 관계 확정 금지 |
| is_current / is_withdrawn | bool | 현재 활성 공시·철회 여부 |
| raw_path / raw_sha256 / source_url | Char / Char(64) / URL | ZIP 원본·해시·키 없는 공시 URL |
| active_parser_version | Char nullable | 승인해 사용하는 블록 세트 버전 |
| analysis_state / error_code / processed_at | enum / Char nullable / datetime nullable | pending/processing/ready/failed, 안전한 오류 코드 |

논리 그룹은 `(company, fiscal_year, report_type)`이고 한 그룹의 is_current=true는 최대 1개(조건부 UniqueConstraint). rcept_no는 버전별 유일하다. 새 정정본을 받아도 과거 원문·스냅샷·청크를 삭제하지 않는다. 동일 접수번호의 바이트가 달라지면 해시별 파일을 보존하고 격리한다. filed_at은 출처 공개 시간이며 DB inserted_at과 다르다.

### SourceBlock — industry_radar

| 필드 | 타입/제약 | 용도 |
|---|---|---|
| report / parser_version / block_key | FK / Char / Char | `(report, parser_version, block_key)` unique |
| order / section_path / kind | int / JSON string array / enum paragraph,table | 문서 순서·제목 경로·유형 |
| text / text_sha256 | Text / Char(64) | 정제한 표준 텍스트와 정확한 인용 기준 |
| table_data | JSON nullable | rows, cell rowspan/colspan, headers, unit, notes, related_block_ids |
| source_locator | JSON | XML 멤버명·line·XPath·정제/보정 내역 |
| review_state | enum | ready/quarantined. 파싱 오류·표 구조 손상은 격리 |

블록 text는 생성 후 불변이다. 파서/정제 규칙이 바뀌면 새 버전을 만든다. 인용 offset은 이 text의 Python Unicode code point 기준 `[start,end)`다. JS UTF-16 substring 위치로 재계산하지 않고 서버가 quote를 반환한다. XML과 표준 text는 공백·태그가 달라질 수 있어 원본 locator/hash도 함께 보존한다.

### CompanySnapshot — industry_radar

| 필드 | 타입/제약 | 용도 |
|---|---|---|
| report | FK BusinessReport | 기업/연도는 report에서 파생, 중복 FK 없음 |
| processing_key | Char(64) | 원문·파서·프롬프트·스키마·LLM 모델 해시 |
| facts / validation | JSON | 사업/제품/서비스/기술/R&D 및 인용, 기계 검사 결과·거절 사유 |
| feature_text / feature_parts | Text / JSON | 승인된 추천용 정제 텍스트, 항목별 문구/원문 참조 |
| llm_model / prompt_version / schema_version | Char | 추출 provenance |
| review_status / reviewed_by / reviewed_at | enum / nullable FK User / datetime nullable | 의미 승인. 자동 검사와 다름 |
| is_active | bool | report 내 현재 추천 입력 버전 |
| embedding / embedding_model / embedding_dimensions | Vector(1536) nullable / Char / int | **기업 유사도용** 벡터 |
| embedding_input_hash / embedded_at | Char(64) / datetime nullable | 재임베딩 판단 |

`(report, processing_key)` unique, report당 active 승인본 최대 1개. 상태는 pending/machine_valid/review_required/approved/rejected다. `machine_valid`만으로 추천에 노출하지 않는다. approved여도 뒤늦은 오류가 있으면 review_required로 되돌리고 비활성화한다. 승인자·사유를 validation의 작은 review_history 배열에 남긴다. 임베딩 실패는 승인된 사실을 지우지 않고 embedding을 null로 둔다.

### BusinessCase — industry_radar

| 필드 | 타입/제약 | 용도 |
|---|---|---|
| company / case_key | FK Company / Char(120) | `(company,case_key)` unique. 제품·시장 기준 검토한 안정 키 |
| title / existing_business / expansion_business | Char / Text / Text | 기존 역량·확장 분야 |
| canonical_tags / subject | JSON | 정규 제품/시장 태그, 실제 주체 명칭·corp_code nullable·본사/자회사/그룹 |
| first_event_date | JSON nullable | 근거로 확인된 최초 사건의 부분 날짜. 모르면 null |
| first_observed_fiscal_year | int nullable | 표본에서 처음 관찰된 사업연도. 실제 진입연도 아님 |
| review_status / is_active | enum / bool | approved 사례만 후보로 사용 |

키를 제목 문자열/LLM 출력 그대로 만들지 않는다. 같은 열관리 사업군의 냉각수·공조를 묶되 observation의 product_label로 하위 제품을 보존한다. 서로 다른 사업을 합칠 위험이 있으면 검토자가 분리/연결하고 키 변경 매핑을 파일 이력에 남긴다. 미검증 사례를 신규 진입으로 확정하지 않는다.

### CaseObservation — industry_radar

| 필드 | 타입/제약 | 용도 |
|---|---|---|
| case / report | FK BusinessCase / FK BusinessReport | 사례에 대한 공시별 관찰 |
| event_key / product_label / change_kind | Char / Char / new,progress,expansion,withdrawal,restatement | 사건 정규 키·하위 제품 |
| stage | enum | 아래 단계의 원문 근거 판정 |
| event_date / planned_production_date | JSON nullable / JSON nullable | 실제 사건과 미래 계획의 부분 날짜 분리 |
| order_received / production_confirmed / revenue_confirmed | nullable bool | 모르면 null, 명시적 부정만 false |
| summary / evidence / validation | Text / JSON array / JSON | 주장·근거·검사/검토 이력 |
| review_status / reviewed_by / reviewed_at | enum / nullable User / datetime nullable | 승인 상태 |

`(case, report, event_key)` unique. 같은 사건이 여러 연도에 반복돼도 observation은 관찰 이력으로 남기고 사례 수는 BusinessCase 1개로 센다. 타임라인은 `(case,event_key,stage,event_date)`가 같은 반복 관찰을 묶어 원문 버전 목록을 제공한다. stage를 해마다 새 진입으로 세지 않는다.

부분 날짜는 `{"value":"2025-07","precision":"month"}`처럼 보존한다. precision은 day/month/year이고 value는 해당 ISO 길이로 검증한다. 2025년 7월을 임의로 7월 1일로 만들거나 2026년 양산 예정을 실제 일자로 만들지 않는다. 불명은 필드 전체 null이다. 정렬용 구간 시작/끝은 계산하되 이를 실제 사건일로 표시하지 않는다.

stage: planned/research/development/commercialized/production_supply/revenue_generating/expanding/withdrawn/unknown. 수주만 있으면 planned 또는 실제 개발 근거가 있는 단계로 두고 order_received=true. 매출/양산은 각각의 명시적 근거가 있어야 한다. 미래 예정일이 지났다고 자동 승급하지 않는다. 단계는 단조 증가 순서가 아니며 지연·철수·정정이 가능하다.

같은 report/event_key를 다시 추출했다고 승인된 관찰을 자동 덮어쓰지 않는다. 새 제안은 manifest/validation의 pending_proposal로 보관하고, 재승인 시 이전 stage/summary/evidence/추출 processing_key/검토 이력을 validation.history에 보존한 뒤 교체한다. 원문 버전 자체가 바뀌면 다른 report의 observation이다. 스냅샷 버전과 관찰의 출처 processing_key를 validation에 연결한다.

### DocumentChunk — industry_radar

| 필드 | 타입/제약 | 용도 |
|---|---|---|
| report / parser_version / chunking_version / chunk_index | FK / Char / Char / int | 블록·청킹 버전별 순서 |
| processing_key | Char(64) | 입력·파서·청킹·임베딩 모델 fingerprint |
| text / source_spans / section_path | Text / JSON array / JSON array | 검색문·부모 블록/offset·절 |
| embedding / embedding_model / embedding_dimensions | Vector(1536) nullable / Char / int | **RAG 검색용** 벡터 |
| input_sha256 / is_active / created_at | Char(64) / bool / datetime | 재실행·활성 세트 |

`(report, processing_key, chunk_index)` unique. 같은 report에서 현재 활성 processing_key는 하나로 service transaction 검증한다(청크 여러 행이라 report+active unique는 사용 불가). 청크는 ready SourceBlock만 참조하고 SQL/Python의 버전 필터를 강제한다. 긴 표의 헤더/단위 반복과 출처 span을 보존한다.

## 3. 근거 JSON 계약

```json
{"source_block_id": 501, "text_sha256": "example-sha256", "start": 10, "end": 24, "quote": "원문 부분문자열", "claim_key": "new_businesses.0"}
```

예시는 실제 DB 값/offset이 아니다. 저장 전에 `block.text[start:end] == quote`, text_sha256, report/회사/파서 버전, 허용 source ID를 검사한다. 표 단위는 별도 블록 근거도 함께 참조한다. 근거는 중복 인용 테이블 대신 JSON으로 두되 FK가 자동 보장되지 않는 비용을 수용한다. 해당 검사는 serializers/services와 승인 명령에서 수행하고 참조 블록 물리 삭제를 금지한다. cross-row 조건을 DB CheckConstraint로 해결했다고 쓰지 않는다.

## 4. 시간·정정·벡터 무결성

- 현재 검색: 요청 연도와 cutoff 이하의 공시 중 최종 유효 버전을 선택하고 ready·approved·active 벡터가 있어야 한다. 정정본 미처리 시 이전본을 몰래 섞지 않고 data_pending을 반환한다.
- 과거 검색: is_current만 보지 않고 **해당 cutoff까지 공개된 버전**을 선택한다. 이전 원문이 없으면 historical_version_missing이며 최신 정정본으로 대체하지 않는다. 스냅샷 특징은 선택 보고서 내부 근거만 사용한다.
- observation은 본사·자회사·그룹을 구분하며 source report.company와 case.company가 같아야 한다. 주체가 다르면 subject를 명시하고 승인이 필요하다. 다른 회사의 근거를 갖다 붙이지 않는다.
- 모델은 MVP에서 하나의 1536차원만 활성화한다. embedding_dimensions=1536, embedding_model=text-embedding-3-small 및 finite/nonzero 검사를 강제한다. 다른 모델·차원을 한 검색에서 섞지 않는다. 모델 교체는 새 processing_key/비활성 세트 생성 후 별도 마이그레이션 검토 대상이다.
- report 그룹, SourceBlock의 report/order, observation의 case/report, chunk의 report/active를 B-tree 인덱스로 시작한다. 벡터는 작은 데이터에서 exact 검색. HNSW는 측정 후 결정한다.

## 5. 의도적으로 만들지 않는 테이블

추천 결과는 승인 데이터에서 계산해 응답하며 캐시 JSON에 알고리즘/데이터 버전만 기록한다. 영구 추천/대화 이력은 MVP 제외다. 모델 설정·호출 usage·작업 manifest는 검증/운영 파일에 둔다. 기능 요구가 생기기 전 범용 Job/ModelRegistry/Evidence 테이블을 추가하지 않는다. 앱별 모델 추가 순서와 마이그레이션 소유자는 DEVELOPMENT_PLAN.md에 정의한다.

## v2 커뮤니티·산업 분류

기존 7개 도메인 모델+기본 User는 유지한다. 새 테이블은 industry_radar가 소유하며 코드/migration은 미구현이다. ERD.dbml이 편집 기준이고 최신 제공 시각 자료는 [outputs/ERD.png](../outputs/ERD.png)다. 이전 그림은 제거하고 Git 이력으로 확인한다. 전체 한글 필드 설명은 START_HERE.md에 접어서 제공한다.

| 모델/필드 | 타입·PK/FK·제약 | 관계·인덱스 |
|---|---|---|
| Company.industry_category | Char(40), blank 허용 | 팀 주 분류 12개 코드, 원본 industry_code 보존 |
| Company.industry_tags | JSON array, default [] | 복합사업 보조 태그, unique 기업 집계와 무관 |
| Company.industry_classification_version | Char(40), blank 허용 | 분류 근거/관측일은 profile 메타데이터 |
| InsightPost.id | BigAutoField PK | industry_radar 소유 |
| InsightPost.author | FK 기본 User, PROTECT | User 1:N Post, 서버 작성자 지정 |
| InsightPost.company | nullable FK Company, PROTECT | Company 1:N Post, 한 글 한 기업 또는 미연결 |
| InsightPost.title | Char(200), trim 후 1~200 | 빈 문자열 금지 |
| InsightPost.body | Text, trim 후 1~10000 | API 본문 크기 제한도 적용 |
| InsightPost.created_at/updated_at | aware datetime | 자동 생성/수정 시각 |
| InsightPost.is_active | bool default true | DELETE는 비활성화, 댓글 API도 부모 비활성시 404 |
| InsightComment.id | BigAutoField PK | Post 1:N Comment |
| InsightComment.post | FK InsightPost PROTECT | 부모 존재/공개·소속 검증 |
| InsightComment.author | FK User PROTECT | User 1:N Comment |
| InsightComment.body | Text, trim 후 1~2000 | plain text |
| InsightComment.created_at/updated_at | aware datetime | 자동 시각 |
| InsightComment.is_active | bool default true | 비활성 댓글 목록/직접조회 제외 |

Post는 (is_active,created_at,id), (company,is_active,created_at,id), Comment는 (post,is_active,created_at,id) B-tree를 시작안으로 둔다. 기존 FK 인덱스와 중복은 migration MR에서 검토한다. 정렬 Post=-created_at,-id, Comment=created_at,id. 관리자는 운영 명령으로 숨김 가능하며 일반 PATCH/DELETE에서 타인 작성자 권한을 자동 우회하지 않는다. User 삭제 대신 비활성화를 우선한다. 좋아요/관심기업/추천저장은 선택 기능 때 별도 모델 검토한다.

산업 주 분류 코드는 automotive_transport, electrical_electronics, semiconductor, machinery_equipment, chemical_materials, metal_steel, battery_energy, robotics_automation, bio_medical, food_consumer, textile_fashion, it_software다. 기존 검증 비상장 기업은 보존하되 최종 상장기업 120개 집계에서 제외한다.

부분 날짜는 Python에서 구간 시작/끝·unknown fallback·id를 사용해 결정적으로 정렬하는 안을 유지하고 JSONB 전체 B-tree를 시간 인덱스로 보지 않는다. filed_at_precision 저장 필드는 v2에서 추가하되 기존 데이터가 있으면 출처로 backfill하고 불명은 unknown이다. 모델/마이그레이션 실제 적용은 별도다. 기존 길이·review_status·reviewed_by 삭제 정책 등 미정은 OPENAPI_REVIEW에 남아 있다.
# 회원 확장 변경 안내 (2026-12-11)

기존 User/FK를 유지하며 accounts에 AccountProfile(닉네임), MemberCompanyProfile(회사명·사업 소개·산업·관심 키워드), SocialAccount(검증한 Google 식별자)를 추가했다. 상세 필드·제약은 accounts/models.py와 accounts/0001_initial.py가 현재 구현 기준이다. [회원 설정 안내](ACCOUNT_SETUP.md)를 참고한다. 아래 기존 ERD와 제출 이미지의 9개 업무 모델 설명은 회원 확장 이전 범위다. JWT token_blacklist와 sessions의 프레임워크 테이블도 추가되며 수동 생성하지 않는다.
