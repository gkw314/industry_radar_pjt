# 서비스 API 계약

2026-12-22 개발 브랜치 기준. 전체 경로와 요청·응답 스키마는 [OpenAPI](openapi.yaml)를 참고한다. 경로의 숫자 ID는 DB 기본 키다. DART 고유번호와 종목코드는 검색 값으로 사용한다. 프런트는 같은 origin의 상대 경로 `/api/`를 사용하며 경로 끝의 슬래시를 유지한다.

## 인증과 회원 설정

| 메서드·경로 | 접근 | 계약 |
|---|---|---|
| GET `/api/accounts/csrf/` | 공개 | CSRF 쿠키와 `csrf_token` 반환 |
| GET `/api/accounts/session-status/` | 공개 | `has_refresh_cookie` 반환. 비회원 진입 시 CSRF 쿠키를 만들지 않음 |
| GET `/api/accounts/policies/` | 공개 | 약관·개인정보·쿠키 문서, 버전과 해시 |
| POST `/api/accounts/signup/` | CSRF | `login_id`, `email`, `password`, `password_confirm`와 최신 문서 동의. 201 `{user}`. 닉네임은 서버에서 생성 |
| POST `/api/accounts/login/` | CSRF | `login_id`, `password` → `{access, user, csrf_token}`와 Refresh 쿠키 |
| POST `/api/accounts/token/refresh/` | CSRF + Refresh 쿠키 | 빈 객체 → `{access}`와 회전한 Refresh 쿠키 |
| POST `/api/accounts/logout/` | CSRF | 빈 객체. 현재 브라우저의 Refresh 쿠키를 정리하고 204 반환 |
| GET, PATCH `/api/accounts/me/` | 회원 | 본인 조회, `{nickname}`으로 닉네임 1회 변경 |
| GET, PUT `/api/accounts/me/company/` | 회원 | 직접 입력 회사와 산업 선택지 조회, 회사 프로필 전체 교체. 최초 저장 201, 수정 200 |
| GET, PUT, DELETE `/api/accounts/me/analysis-target/` | 회원 | 비교용 DART 기업 조회·선택·해제. PUT은 `{company_id}`. 미선택 시 `{target: null}` |
| GET, POST, DELETE `/api/accounts/me/consents/` | 회원, POST·DELETE는 CSRF 추가 | 동의 이력 조회, 최신 동의 저장, 동의 철회. 철회하면 현재 브라우저 로그인이 종료됨 |
| GET `/api/accounts/social/providers/` | 공개 | Google·Kakao 활성 여부 |
| POST `/api/accounts/social/{provider}/start/` | CSRF | 신규 가입은 최신 문서 동의, 기존 계정은 `login_only: true`. 제공자 인증 URL 반환 |
| GET `/api/accounts/{provider}/callback/` | 소셜 로그인 흐름 | 제공자 응답 처리 후 서비스 경로로 302 이동 |

회원 API는 `Authorization: Bearer <access>`를 사용한다. Access는 10분, HttpOnly Refresh 쿠키는 7일이며 갱신 시 회전한다. CSRF가 필요한 요청은 쿠키와 `X-CSRFToken`을 함께 보낸다. 동의가 없는 회원에게는 일반 회원 API가 403 `consent_required`를 반환한다. 재동의에 필요한 계정 조회와 동의 API는 접근 가능하다. 가입 동의와 AI 실행별 외부 전송 동의는 별도로 받는다. [인증](AUTH_API.md) · [개인정보 동의](PRIVACY_CONSENT.md) · [소셜 로그인](SOCIAL_LOGIN_SETUP.md)

## 공개 기업 탐색과 비교

| 메서드·경로 | 계약 |
|---|---|
| GET `/api/companies/` | 기업명·한글 초성·종목코드·DART 고유번호 검색. `supported_only`, `has_reports`, `industry`, `year`, 페이지 조건. 응답에 `filters` 포함 |
| GET `/api/companies/suggestions/` | `q` 자동완성 후보 최대 6건 |
| GET `/api/companies/{id}/` | 기업 정보, 수집·분석 가능 연도, 공개 기업 개황 |
| GET `/api/companies/{id}/reports/` | 선택 기업의 공개 보고서 메타데이터·사업개요 발췌. `year`, `as_of`, `include_versions`, 페이지 조건 |
| GET `/api/companies/{id}/financials/` | 연간 사업 실적, 검증된 재무 수치·지표 및 출처. 회계 범위와 기간 비교 상태 포함 |
| GET `/api/companies/{id}/revenue-structures/` | 검토한 사업부문별 매출 구조·기간 비교·출처 |
| GET `/api/companies/{id}/research-evidence/` | 수집된 기업 특허 후보·전국 산업 참고 지표 |
| GET `/api/companies/compare/` | `company_id`, `peer_id`, 선택 `year`, `scope`, `as_of`. 두 기업의 공시·재무·사업 근거와 비교 버전 반환 |

비교는 같은 사업연도와 유효한 재무 작성 기준을 확인한다. 회계기준·통화·기간 비교 조건이 맞지 않으면 차이 계산을 보류한다. 사업 유사도는 호환되는 승인 벡터가 있을 때 계산하며, 수치가 부족하면 화면에 자료 부족 상태를 표시한다. 사업보고서 대신 감사보고서가 있는 기업도 수집 데이터에 따라 비교할 수 있다.

## 회원 회사 정보 기반 AI API 설계

| 메서드·경로 | 계약 |
|---|---|
| GET, POST `/api/benchmark/me/analysis/` | 직접 입력한 내 회사의 최근 분석 조회·실행. POST는 `expected_profile_hash`와 `external_ai_consent: true` 필요 |
| GET, POST `/api/benchmark/me/recommendations/` | 내 회사 사업과 유사했던 과거 기업 및 이후 승인 확장 사례 조회·계산. 선택 AI 설명은 별도 동의 필요 |
| POST `/api/benchmark/strategy/` | 사용자가 선택한 DART 기업 두 곳의 공개 공시·재무를 바탕으로 검토할 전략 생성. 명시적 전송 동의 필요 |
| GET, POST `/api/benchmark/industry-strategy/` | 등록한 내 기업의 사업부문 조회, 동일 산업 기업 및 근거 미리보기, 동의 후 신사업·기존 사업 개선 전략 생성 |
| GET, POST `/api/benchmark/me/reports/` | 저장한 비교 보고서 목록과 새 보고서 저장. POST에는 비교 조건, `comparison_version`, 본인의 `strategy_id`가 필요 |
| GET `/api/benchmark/me/reports/{id}/` | 본인에게 저장된 비교·전략 스냅샷 열기 |

직접 입력 분석과 DART 기업 비교는 서로 다른 입력을 사용한다. 비교 데이터나 전략의 버전이 맞지 않으면 저장은 409를 반환한다. 같은 버전 저장은 기존 보고서를 반환한다. 추천·AI 처리의 검증과 실패 정책은 [AI 계약](AI.md)을 따른다.

전략 호출이 실패하면 응답의 `attempt`에 본인 실행의 `event_id`, `status`, `last_error_code`, `retry_allowed`를 제공한다. 확정 실패이고 `retry_allowed: true`인 경우에만 같은 비교 조건과 최신 `retry_event_id`를 보내 명시적으로 재실행할 수 있다. 재실행은 별도 호출로 사용량에 포함되며 이전 실패 기록은 유지한다. 진행 중·타임아웃 등 완료 여부가 불명확한 요청은 409로 차단하고, 완료 결과는 캐시를 재사용한다. 일반 오류에는 `attempt`가 없을 수 있다.

### 사업부문 기반 산업 전략

1. 로그인한 회원은 마이페이지 분석 대상에 내 기업을 등록한다. `GET /api/benchmark/industry-strategy/`로 원문이 검증된 연간 사업부문 `segments`와 공시 사업연도·원문 링크·산업군 제안을 조회한다. 항목은 같은 사업부 이름 기준 최신 검증 건이며, 요청에 `as_of`를 지정할 수 있다.
2. GET에 `segment_id`를 보내 미리보기를 조회한다. 현재 자동 연결 범위는 삼성전자 DS 부문과 반도체 제조업 `261`이며 하위 업종 코드를 포함한다. 그 밖의 사업부문은 `industry_code`를 명시한다. 승인된 사업부문이 없는 경우에는 `business_name`과 정확한 업종 코드 `industry_code`를 함께 보내 원문을 대조할 수 있다. 수동 선택 코드는 기업 원장의 코드와 일치하는 기업을 검색한다. [한국표준산업분류 항목표](https://sri.kostat.go.kr/boardDownload.es?bid=107&list_no=428660&seq=6#page=63)
3. 미리보기의 `status`는 `selection_required`, `industry_required`, `target_evidence_missing`, `peer_evidence_missing`, `ready` 중 하나다. 동일 사업연도의 비교 자료가 있는 기업 후보 수는 `eligible_peer_count`로 표시하며 공개 공시의 근거를 확인한 최대 5개사를 `peers`로 반환한다. 사업보고서를 감사보고서보다 우선한다. 출처 목록의 `role`은 `target` 또는 `peer`다.
4. `ready` 상태가 되면 동일 입력과 `analysis_version`, `external_ai_consent: true`를 POST로 보낸다. 결과에 `new_business_opportunities`, `existing_business_improvements`, `missing_data`, `sources`, `strategy_id`가 포함된다. 제안마다 내 기업과 타 기업 양쪽의 출처가 필요하다. 공시·대상 기업·비교 집합이 바뀌면 미리보기 버전을 갱신해야 한다. 호출 한도와 재실행·캐시는 두 기업 전략과 공통 정책을 사용한다.

## 공시와 사례에 질문하기

| 메서드·경로 | 회원 계약 |
|---|---|
| GET, POST `/api/radar/company-chat/` | GET은 `company_id`의 검색 가능 연도 조회. POST는 선택 기업의 사업·감사보고서와 검증 재무 지표를 검색 |
| GET, POST `/api/radar/chat/` | GET은 이용 가능한 승인 사례 조회. POST는 지정한 `case_id`의 승인 공시 발췌를 검색 |

POST는 공통으로 `company_id`, `years`, `question`, `external_ai_consent: true`를 받는다. 기준일 `as_of`는 생략 시 오늘(KST)이다. 이어지는 질문은 `previous_questions`를 최대 3개 보낼 수 있다. 검색 결과에 답변할 근거가 부족하면 `unknown`을 반환한다. 응답의 `claims`와 `citations`로 답변과 근거를 연결한다. [RAG 구현](RAG_IMPLEMENTATION.md)

## 커뮤니티

| 메서드·경로 | 계약 |
|---|---|
| GET, POST `/api/radar/posts/` | 공개 목록·검색과 회원 작성. `mine=true`는 회원 전용. 글 작성은 제목·본문과 선택 기업 ID를 받음 |
| GET `/api/radar/post-companies/` | 글에 연결할 공개 기업 검색. 기업명·종목코드로 최대 30건 반환 |
| GET, PATCH, DELETE `/api/radar/posts/{id}/` | 공개 상세, 작성자 수정·삭제. 상세 GET은 조회 수 증가 |
| GET, POST `/api/radar/posts/{id}/comments/` | 공개 댓글 목록과 회원 댓글 작성 |
| GET, PATCH, DELETE `/api/radar/comments/{id}/` | 공개 댓글 조회와 작성자 수정·삭제 |
| PUT, DELETE `/api/radar/posts/{id}/like/` | 회원 글 좋아요·해제 |
| PUT, DELETE `/api/radar/comments/{id}/like/` | 회원 댓글 좋아요·해제 |
| PUT, DELETE `/api/radar/posts/{id}/scrap/` | 회원 글 스크랩·해제 |
| GET `/api/radar/me/scraps/` | 내 활성 게시글 스크랩 목록 |

글/댓글의 수정·삭제 권한은 서버에서 확인한다. 삭제는 비활성화로 처리한다. 글은 `view_count`, `comment_count`, `liked`, `like_count`, `scrapped`로 화면 상태를 제공한다. 목록의 회원 상태는 유효한 Access를 함께 보낼 때 개인화된다.

## 공통 응답 및 화면 처리

- 목록 엔드포인트의 페이지 응답은 `count`, `next`, `previous`, `results`를 사용한다. 조건 조회가 실패하면 기존 데이터가 없는 상태와 서버 오류를 화면에서 구분한다.
- 오류 외피는 `{error: {code, message, fields}}`다. 401은 인증, 403은 권한·동의·CSRF, 409는 버전 불일치 또는 처리 상태, 429는 제한 도달을 나타낼 수 있으므로 코드도 확인한다.
- 초기 설계 API ID는 요구사항과 초기 제출물의 추적에 사용한다. 현재 호출 가능한 경로는 이 문서와 [OpenAPI](openapi.yaml)를 기준으로 확인한다.
