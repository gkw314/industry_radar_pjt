# 무료 시연 배포 준비 — Render

Vue 빌드와 Django API를 하나의 HTTPS 주소에서 제공하고 Render PostgreSQL(pgvector)에 연결한다. 기존 쿠키·CSRF 계약을 유지한다. 기존 README.md는 수정하지 않는다.

## 현재 상태와 비용

- 저장소에는 Dockerfile, 운영 설정, Render Blueprint만 준비했다. 클라우드 자원을 아직 생성하지 않았다.
- Web과 PostgreSQL 모두 `plan: free`이다. 유료 자원·결제·자동 업그레이드는 설정하지 않는다.
- 무료 Web은 15분 미사용 시 중지되며 다시 열 때 약 1분이 걸릴 수 있다. 무료 PostgreSQL은 1GB이고 **생성 30일 후 만료**된다. 장기 운영용 구성은 별도 결정한다.
- 무료 Web의 파일은 재배포/재시작 시 사라진다. 원문 ZIP을 영구 보관하는 장소로 사용하지 않는다.
- GMS API는 호스팅 무료 여부와 별개로 할당량을 사용할 수 있다. 초기 배포에는 API 키를 넣지 않으며 빌드·시작 과정에서 수집이나 AI 호출을 실행하지 않는다.

공식 제한: https://render.com/docs/free

## 1. 계정과 저장소 연결

1. Render 무료 계정을 만든다. 결제 수단을 요구하거나 Free가 표시되지 않으면 생성하지 않고 확인한다.
2. 현재 소스는 SSAFY의 자체 GitLab(`lab.ssafy.com`)에 있다. Render의 GitLab 연결이 이 호스트의 비공개 저장소까지 지원하는지는 확인이 필요하다.
3. 바로 연결되지 않으면 사용자가 소유한 **비공개 GitHub 저장소**로 배포 브랜치를 전달하거나 비공개 컨테이너 레지스트리를 연결한다. 이 단계는 계정·저장소 권한을 확인한 후 진행한다. 원본 저장소 공개 전환은 필요하지 않다.
4. `feature/free-deployment`를 배포 대상으로 선택한다. 이 브랜치는 `feature/session-timeout`의 세션 정책과 README 초안 커밋도 포함한다. develop/main에 직접 push하지 않는다.

공식 Git 연결: https://render.com/docs/git-provider

## 2. Blueprint 생성

Render에서 New → Blueprint → 접근 가능한 비공개 저장소 → `render.yaml`을 선택한다. 미리보기에서 **Web Free 1개 + PostgreSQL Free 1개**, Singapore, PostgreSQL 16을 확인한다. 다른 유료 자원이 나타나면 적용하지 않는다.

`DJANGO_SECRET_KEY`는 플랫폼에서 생성하고 DB 호스트/이름/계정/암호는 DB 참조로 연결한다. `RENDER_EXTERNAL_HOSTNAME`은 Render가 제공한다. `.env` 업로드나 비밀값의 Git 커밋은 하지 않는다.

컨테이너는 다음 순서로 동작한다.

1. Node에서 `npm ci`, Vue production build.
2. Python에 기존 의존성과 Gunicorn/WhiteNoise 설치. 개발용 `requirements.txt`는 유지한다.
3. 시작 시 `migrate --noinput` 실행. 실패하면 서버를 열지 않는다. 첫 migration이 pgvector 확장을 설치하므로 해당 권한/확장 지원을 실제 DB에서 확인한다.
4. Gunicorn worker 1개/thread 4개로 실행하고 WhiteNoise가 Vue assets를 제공한다.
5. `/healthz`로 프로세스 응답을 확인한다. DB 상태는 migration과 아래 실제 API 확인으로 별도 검증한다.

공식 Blueprint: https://render.com/docs/blueprint-spec

## 3. 공개 기업 데이터 이전

새 DB는 migration만으로 기업/사업보고서가 채워지지 않는다. 데이터 이전 전에는 검색 결과가 비어 있는 것이 정상이다.

- **로컬 DB 전체 dump/restore 금지:** 사용자 계정, 비밀번호 해시, 로그인 세션, 회원 회사 소개, 질문·사용 이력까지 함께 옮기지 않는다.
- 기업·보고서·출처 블록·승인 분석·사례·검증 매출·공개 특허/통계만 선별해야 한다. 검토자 사용자 FK는 계정 제외에 맞춰 처리해야 하므로 앱 전체 `dumpdata`를 그대로 쓰지 않는다.
- 현재 자료 크기와 관계를 확인한 뒤 공개 데이터 전용 export/import를 준비하고, 암호화 연결로 빈 배포 DB에 넣는다. 이 절차는 아직 구현/실행하지 않았다.
- `docs/data/*sources*.json`과 `collect_reviewed_sample --sources ... --collect`로 일부 원문을 재수집할 수도 있다. 단, 원문 ZIP은 무료 Web에 영구 보관되지 않는다.
- 승인 분석 재생성 명령은 GMS 호출 가능성이 있으므로 초기 배포의 자동 시작 명령에 넣지 않는다.

## 4. 외부 API 설정과 공개 전 확인

실제 AI 검증을 진행하기로 정한 뒤 플랫폼 비밀 환경변수로 `GMS_KEY`, `GMS_BASE_URL`, `LLM_MODEL`, `EMBEDDING_MODEL`을 설정한다. 모델/차원은 현재 확인된 로컬 설정을 사용하고 임의로 바꾸지 않는다. 수집/새로고침에 필요할 경우에만 `DART_API_KEY`, `KIPRIS_API_KEY`, `KOSIS_API_KEY`를 설정한다. 키는 채팅으로 보내지 않는다.

운영 설정은 AI 일일 제한을 활성화하지만 이것만으로 전체 API 비용 상한을 보장하지 않는다. 키를 추가하기 전 제공자의 할당량도 확인한다.

확인 순서:

1. HTTPS `/`, `/companies`, 기업 상세 직접 접속/새로고침, CSS·WebP 정상 표시.
2. 비로그인 기업 검색·보고서 열람. 데이터가 들어간 후 결과 건수/출처 대조.
3. 회원가입·로그인·CSRF·refresh 쿠키·로그아웃. 운영 쿠키 Secure 확인.
4. 세션 30분 유휴/1분 전 안내/8시간 상한, 탭 동기화.
5. 허용한 범위에서 추천→근거→RAG 실제 요청. GMS 호출 비용/타임아웃 확인.
6. `/api/missing/`, 잘못된 asset URL이 HTML 성공으로 가려지지 않는지 확인.
7. DB 만료일을 기록하고 만료 전 공개 자료 백업 또는 종료.

## 구성 파일

| 파일 | 역할 |
|---|---|
| `Dockerfile`, `.dockerignore` | Vue+Python 이미지, .env/로컬 DB/원문 제외 |
| `deploy/requirements.txt` | 운영 서버 의존성 |
| `deploy/start.py` | migration 후 Gunicorn 실행 |
| `backend/config/settings_deploy.py` | HTTPS/호스트/DB TLS/정적 파일/일일 제한 |
| `backend/config/urls_deploy.py` | API·Vue 경로·상태 확인 |
| `render.yaml` | 무료 Web+DB 연결 선언 |

실제 공개 URL, Render의 저장소 접근, 클라우드 DB migration/자료 이전 및 실제 HTTPS 로그인 검증은 계정 연결 후 확정한다.

## 로컬 검증 결과 (2026-12-18)

- Linux Docker 이미지 빌드 성공(Vue production build와 운영 패키지 설치 포함).
- 배포 경로/설정 테스트 7개 통과. DB/외부 API를 호출하지 않는 테스트다.
- 실제 컨테이너의 Gunicorn+WhiteNoise에서 `/`, 기업 상세 직접 접속, 마이페이지, `/healthz`, CSRF 응답, Vue JS 파일 제공 확인.
- HTTPS 리다이렉트 301, 허용하지 않은 Host 400, 없는 API/asset 404 확인. Django check 통과.
- 테스트 컨테이너는 종료했다. 클라우드 DB/로그인/실제 TLS 인증서는 아직 검증하지 않았다.
