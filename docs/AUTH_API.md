# JWT 인증 API: 프런트·커뮤니티 연결 기준

## 2026-12-18 로그인 유지 정책 (최신)

`accounts.0004_login_session`으로 로그인별 서버 상태를 추가한다. 기존 사용자·프로필·공시 데이터는 변경하지 않는다.
기존 sid 없는 토큰은 한 번 다시 로그인해야 한다. 아래 과거 구현 기록보다 이 절의 정책이 우선한다.

- 미사용 30분 자동 종료, 만료 1분 전 ‘로그인을 유지할까요?’ 안내.
- 로그인 후 최대 8시간. 활동·토큰 갱신·유지 버튼으로 최초 8시간을 연장하지 않는다.
- JWT Access는 최대 10분, Refresh는 최대 8시간이며 둘 다 원래 로그인 만료 시각을 넘지 않는다.
  로그인·Refresh·GET me 응답에 `session`을 추가한다.
- `session`은 id(UUID), server_now, idle_expires_at, absolute_expires_at(ISO 시각), warning_seconds(60)다.
  토큰과 달리 사용자에게 알려줄 만료 메타데이터이며 인증 자격으로 사용하지 않는다.
- 서버는 모든 Bearer 요청에서 sid와 LoginSession의 사용자·폐기·30분·8시간을 확인한다.
  화면의 타이머를 수정해도 서버 만료를 우회하지 못한다. 로그아웃은 같은 로그인 가족의 Access도 즉시 막는다.
- 새 `GET /api/accounts/session/`은 상태만 확인한다. 새 `POST /api/accounts/session/activity/`는
  Bearer+CSRF+빈 JSON을 받아 현재 시각으로 활동을 갱신한다. 클라이언트가 보낸 만료 시각은 거절한다.
- GET 조회·자동 Refresh는 활동을 갱신하지 않는다. 화면은 실제 클릭·키보드·휠·터치에만 활동 요청을
  최대 약 30초 간격으로 전송한다. 경고가 열린 뒤에는 명시적으로 ‘로그인 유지’를 선택해야 한다.
  짧은 활동 요청은 fetch keepalive를 사용해 실제 링크 이동 때 전송이 취소되는 상황을 줄인다.
- 최대 8시간 안내에는 연장 버튼 대신 ‘확인하고 계속하기’를 제공해 만료 전 작성 내용을 저장할 수 있다.
- Refresh 회전은 같은 sid·서버 만료를 유지한다. 쿠키 Max-Age도 남은 절대 시간으로 제한한다.
- 401의 `session_idle_expired`, `session_absolute_expired`, `session_invalid`는 재갱신하지 않고
  화면의 본인 상태·분석 대기를 정리한다. 탭 복귀에는 서버 상태를 재확인한다.
- BroadcastChannel로 같은 브라우저의 유지·로그아웃을 동기화하고 Web Locks가 있으면 다중 탭의
  Refresh를 직렬화한다. 토큰은 localStorage/sessionStorage에 저장하지 않는다.
- logout body에 선택 `session_id`를 허용한다. 다른 탭에서 새로 로그인한 쿠키와 다르면 새 세션을
  잘못 폐기하지 않는다. 입력 생략은 기존처럼 현재 쿠키의 세션을 종료한다.

검증: 인증 21개, 전체 앱 275개 중 271개 통과·4개 제외(SQLite에서 PostgreSQL 동시성 2개,
명시적 실행이 필요한 유료 GMS 2개). 브라우저에서 60초 전 경고·명시적 유지·유지 실패·미사용 만료·
8시간 상한·다중 탭 유지/종료와 상태 조회 지연 시 로컬 만료를 예시 서버 응답으로 확인했다.
시간 계산 단위 검사 3개 및 기존 프런트 단위 검사 7개를 합쳐 10개 통과했다.

```powershell
.\backend\.venv\Scripts\python.exe backend/manage.py migrate accounts
.\backend\.venv\Scripts\python.exe backend/manage.py test accounts --settings=config.settings_auth_test --noinput
node --test frontend/tests/session-timeout/sessionTiming.test.mjs
```

개발 DB에는 새 테이블 생성 migration을 적용했다. 실제 계정 정보를 변경하거나 GMS를 호출하지 않았다.
배포 환경과 구형 브라우저의 Web Locks 미지원 시 다중 탭 동시 Refresh는 추가 확인 대상이다.

설계 참고: [OWASP 세션 만료](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html).
30분·8시간·1분 경고 값은 이 서비스에서 선택한 정책이다.

### 닉네임 1회 변경 정책 추가

user 응답에 can_change_nickname을 추가한다. 자동 생성 이후 최초 닉네임 변경만 허용하고 nickname_changed_at에 시각을 기록한다. 재변경은 409 nickname_change_locked다. 현재와 동일한 닉네임은 400이며 변경 기회를 소비하지 않는다. 화면은 변경 확인·완료 dialog를 제공한다. accounts/0003 migration 적용이 필요하며 기존 닉네임 변경 기록은 없으므로 적용 이전 회원의 과거 변경을 소급 판정하지 않는다. 산업 목록은 서버 12개 선택지와 같은 기본 목록을 화면에도 두어 일시 조회 실패 시 빈 드롭다운을 방지한다. 회사 정보 조회 오류는 별도로 안내한다.

## 마이페이지 API (feature/account-settings)

아래 API는 로그인한 본인 정보만 처리한다. 사용자 ID를 입력받지 않는다.

| Method / URL | 입력 | 성공 |
|---|---|---|
| PATCH /api/accounts/me/ | {nickname}, 2~20자 | 200 {user} |
| GET /api/accounts/me/company/ | 없음 | 200 {company_profile, industries} |
| PUT /api/accounts/me/company/ | company_name,industry,business_description,interests(선택) | 최초 201, 수정 200 {company_profile} |

미등록 company_profile은 null, industries는 {value,label} 배열이다. Bearer Access가 필요하다. 회사명 1~100자, 사업 소개 20~1000자, 관심 키워드 최대 200자, 산업은 반환된 선택지 코드를 사용한다. PUT은 전체 교체이며 관심 키워드 생략 시 빈 문자열이다. 공개 Company 원장과 독립된 사용자 입력으로 저장하고 직접 입력으로 전환할 때 기존 기업 링크를 해제한다. 오류는 기존 400/401/405 형식을 따른다. 닉네임 수정에 아이디·이메일 필드를 보내면 400이다.

마이페이지 화면에서 닉네임·회사 입력과 저장, 산업 선택, 로딩·실패·재시도·입력 보존을 연결했다. 비밀번호 변경·탈퇴는 이번 범위가 아니다. 통합 테스트 10개 및 Vue 빌드 통과. 실브라우저 저장·새로고침 확인은 미실행이며 신규 migration은 없다.

## Vue 연결 후속 (feature/auth-ui)

기존 AuthPage 디자인을 유지해 login_id·필수 이메일·자동 닉네임 API를 연결했다. 가입 성공 후 로그인, 로그인 성공 후 기업 검색으로 이동한다. 공통 auth.js는 Access를 메모리에만 두며 새 페이지 진입 시 CSRF 조회→Refresh→내 정보로 로그인 상태를 복구한다. Header의 로그인/로그아웃 상태와 MyPage의 기본 계정 표를 연결했다. 갱신은 한 페이지 내 중복 요청을 공유한다. 다중 탭의 동시 Refresh 경합은 별도 브라우저 검증 대상이다.

입력 오류·CSRF·요청 제한·네트워크 실패를 표시하고 제출 중 중복 입력을 막는다. 현재 프로필 수정·회사 정보·커뮤니티 인증 API 연결은 별도 작업이다. 실브라우저에서 가입→로그인→페이지 이동/새로고침→마이페이지→로그아웃을 최종 확인해야 한다.

2026-12-11 feature/auth-jwt 구현. 기존 API.md/openapi.yaml의 세션 기반 인증 5개 operation을 대체하는 현재 인증 계약이다. 비인증 업무 API는 기존 계약을 유지한다. 신규 migration은 없다. 회원 프로필 변경·회사 프로필 CRUD·Google 로그인·이메일 소유 검증은 이번 범위 밖이다.

## 요청 순서

1. GET /api/accounts/csrf/ → csrf_token을 메모리에 저장. 브라우저가 csrftoken 쿠키를 저장한다.
2. signup/login/refresh/logout POST에 X-CSRFToken 헤더를 보낸다. Vite 프록시 /api를 사용한다. 비밀번호·토큰을 URL이나 로그에 넣지 않는다.
3. 로그인 응답 access는 메모리에만 저장한다. 로그인으로 CSRF가 회전하므로 응답 csrf_token으로 교체한다.
4. 보호된 API에 Authorization: Bearer <access>를 붙인다. Refresh는 HttpOnly radar_refresh 쿠키이며 JSON에 노출하지 않는다.
5. 새로고침 시 csrf 조회 후 refresh로 Access를 복구한다. Access 만료 시 refresh는 한 번만 공유 실행하고 원래 요청을 한 번 재시도한다. 실패하면 로그인 상태를 비운다. 무한 재시도하지 않는다.
6. 로그아웃 성공 시 Access·사용자 상태를 지운다. 서버는 해당 Refresh를 폐기하고 쿠키를 지운다. 다른 기기의 로그인은 유지한다.

## 엔드포인트

| Method / URL | 입력 | 성공 | 인증 |
|---|---|---|---|
| GET /api/accounts/csrf/ | 없음 | 200 {csrf_token} | 공개 |
| POST /api/accounts/signup/ | login_id,password,password_confirm,email | 201 {user} | 공개+CSRF |
| POST /api/accounts/login/ | login_id,password | 200 {access,user,csrf_token} + Refresh 쿠키 | 공개+CSRF |
| POST /api/accounts/token/refresh/ | {} + Refresh 쿠키 | 200 {access} + 교체 Refresh 쿠키 | CSRF |
| POST /api/accounts/logout/ | {} + 선택적 Refresh 쿠키 | 204 본문 없음, 쿠키 삭제 | CSRF |
| GET /api/accounts/me/ | 없음 | 200 {user} | Bearer Access |

가입 예시:

```json
{"login_id":"radarmember1","password":"<사용자 입력>","password_confirm":"<같은 값>","email":"member@example.com"}
```

user 응답은 {id,login_id,email,nickname}이다. 기존 회원에 AccountProfile이 없으면 nickname은 null이다. 가입은 자동 로그인하지 않는다. 회사 입력은 가입 필수 조건이 아니다. 이메일은 형식을 검증하지만 소유를 인증하지 않았으며 중복도 허용한다. 로그인 식별자는 login_id이다. 닉네임도 중복 허용이다. 알 수 없는 입력 필드·빈 아이디·비밀번호 불일치·취약한 비밀번호·아이디 중복은 400이다. 사용자와 프로필 생성은 같은 transaction으로 처리하며 암호는 해시 저장한다.

신규 가입 아이디는 영문 소문자와 숫자만 허용하며 최대 150자다. 형식 오류와 중복은 각각 다른 문구를 `error.fields.login_id`로 전달한다. 기존 계정의 로그인 규칙은 그대로 적용한다.

## 오류와 보안

```json
{"error":{"code":"validation_error","message":"요청 값을 확인해 주세요.","fields":{"nickname":["이 필드는 최소 2 글자 이상이어야 합니다."]}}}
```

400 validation_error/parse_error(공통 코드는 validation_error), 401 authentication_required(자격 오류·만료·잘못된/폐기된 토큰), 403 csrf_failed/permission_denied, 405 method_not_allowed, 415 unsupported_media_type, 429 rate_limited. 401의 WWW-Authenticate는 Bearer다. 로그인 실패는 계정 없음·비밀번호 오류·비활성을 같은 안내로 처리한다. 로그인/가입/갱신은 IP별 합산 20회/분의 개발용 캐시 제한이다. 이는 단일 프로세스 개발용이며 운영 분산 제한이나 공격 방어를 보장하지 않는다.

Access 최대 10분, Refresh·로그인 전체 최대 8시간, 미사용 30분이다. Refresh 소비 시 이전 토큰을 블랙리스트에 넣고 새 토큰으로 교체한다. PostgreSQL 행 잠금으로 갱신 재사용을 직렬화한다. 로그아웃은 반복 호출해도 204이며 Refresh가 없어도 쿠키를 지운다. 같은 로그인 세션의 Access도 서버에서 폐기 상태를 확인한다. 기본 쿠키 Path=/api/accounts/, SameSite=Lax, HttpOnly, DEBUG=False일 때 Secure다. 변경된 브라우저 origin은 허용 origin/HTTPS 정책과 함께 검토한다.

## 팀원의 커뮤니티 연결

글/댓글 작성자는 request.user로 지정하고 body의 user_id를 신뢰하지 않는다. 조회는 명시적으로 AllowAny, 작성은 IsAuthenticated, 수정/삭제는 작성자 권한을 추가한다. 쿠키만 보낸다고 커뮤니티 API가 인증되지 않는다. 반드시 Authorization 헤더를 보낸다. 비밀번호·이메일은 커뮤니티 작성자 공개 응답에 포함하지 않는다.

## 검증

```powershell
.\backend\.venv\Scripts\python.exe backend/manage.py test accounts --settings=config.settings_auth_test --noinput
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/config/tests
.\backend\.venv\Scripts\python.exe backend/manage.py check
```

인증 통합 테스트 7개(해시/프로필·입력/중복·CSRF·로그인/조회/갱신재사용/로그아웃·비활성·토큰 만료/Method·요청 제한), 기존 검증 9개 통과. 인증 테스트는 별도 메모리 SQLite로 실행하며 실제 개발 DB에 연결하지 않는다. PostgreSQL 동시 갱신 잠금과 브라우저 쿠키 동작은 이번에 실행 검증하지 않았다. API 화면은 아직 없다.

참고: [Django CSRF](https://docs.djangoproject.com/en/5.2/ref/csrf/), [Simple JWT 토큰 정책](https://django-rest-framework-simplejwt.readthedocs.io/en/stable/settings.html).

로그인 아이디의 외부 필드는 login_id로 통일한다. Django 내부 auth.User.username에 매핑하며 기존 사용자·DB·migration은 유지한다. 과거 username 요청은 400이다. 가입 요청에는 nickname을 받지 않고 서버가 탐색자_랜덤문자 형태로 생성한다. 기존 회원의 닉네임은 유지하며 닉네임 변경 API는 후속 구현이다.
