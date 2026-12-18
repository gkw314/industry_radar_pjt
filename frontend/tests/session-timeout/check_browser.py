"""Real production UI with bounded mock session deadlines, no real account edits."""
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import time
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'data/processed/quality-tools'))
from playwright.sync_api import sync_playwright

OUT = ROOT / 'data/processed/session-timeout'
OUT.mkdir(parents=True, exist_ok=True)
checks = []
errors = []


class Server:
    def __init__(self, idle=1800, absolute=28800):
        self.idle = time.time() + idle
        self.absolute = time.time() + absolute
        self.id = '12345678-1234-4234-8234-123456789abc'
        self.activity_count = 0
        self.revoked = False
        self.offline_activity = False
        self.stall_status = False

    def payload(self):
        iso = lambda value: datetime.fromtimestamp(value, timezone.utc).isoformat()
        return dict(id=self.id, server_now=iso(time.time()), idle_expires_at=iso(self.idle),
                    absolute_expires_at=iso(self.absolute), warning_seconds=60)

    def respond(self, route):
        request = route.request
        path = urlparse(request.url).path
        if path.endswith('/session/') and self.stall_status:
            return
        reason = ('session_invalid' if self.revoked else 'session_absolute_expired' if time.time() >= self.absolute
                  else 'session_idle_expired' if time.time() >= self.idle else '')
        status = 200
        if path.endswith('/csrf/'):
            data = {'csrf_token': 'test-only'}
        elif path.endswith('/logout/'):
            if request.post_data_json.get('session_id') == self.id:
                self.revoked = True
            route.fulfill(status=204)
            return
        elif reason:
            status, data = 401, {'error': {'code': reason, 'message': '다시 로그인해 주세요.'}}
        elif path.endswith('/token/refresh/'):
            data = {'access': 'test-only', 'session': self.payload()}
        elif path.endswith('/me/'):
            data = {'user': {'id': 7, 'nickname': '세션검증', 'login_id': 'demo', 'email': 'demo@example.test'}, 'session': self.payload()}
        elif path.endswith('/session/activity/'):
            if self.offline_activity:
                status, data = 503, {'error': {'code': 'unavailable', 'message': '검증용 연결 오류'}}
            else:
                self.activity_count += 1
                self.idle = time.time() + 1800
                data = {'session': self.payload()}
        elif path.endswith('/session/'):
            data = {'session': self.payload()}
        else:
            raise AssertionError(path)
        route.fulfill(status=status, content_type='application/json', body=json.dumps(data))


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe', headless=True)

    def context(server, width=390):
        ctx = browser.new_context(viewport={'width': width, 'height': 900})
        ctx.route('**/api/**', server.respond)
        return ctx

    def page(ctx):
        result = ctx.new_page()
        result.on('pageerror', lambda e: errors.append(str(e)))
        result.goto('http://127.0.0.1:4175/')
        result.get_by_role('button', name='로그아웃', exact=True).wait_for()
        return result

    server = Server(idle=62)
    ctx = context(server)
    tab = page(ctx)
    assert tab.locator('.session-dialog[open]').count() == 0
    tab.get_by_role('heading', name='로그인을 유지할까요?', exact=True).wait_for()
    assert server.activity_count == 0
    tab.screenshot(path=str(OUT / 'warning-390.png'))
    tab.get_by_role('button', name='로그인 유지', exact=True).click()
    tab.locator('.session-dialog[open]').wait_for(state='hidden')
    assert server.activity_count == 1
    assert tab.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert tab.evaluate('localStorage.length===0 && sessionStorage.length===0')
    checks.append('60_second_warning_and_explicit_keep')
    ctx.close()

    server = Server(idle=3)
    ctx = context(server, 1365)
    tab = page(ctx)
    tab.get_by_role('heading', name='로그인을 유지할까요?', exact=True).wait_for()
    tab.get_by_text('30분 동안 활동이 없어 로그아웃되었어요.', exact=True).wait_for()
    assert tab.get_by_role('button', name='로그아웃', exact=True).count() == 0
    checks.append('idle_expiry_clears_auth')
    ctx.close()

    server = Server(absolute=3)
    ctx = context(server)
    tab = page(ctx)
    tab.get_by_role('heading', name='다시 로그인할 시간이 다가왔어요', exact=True).wait_for()
    assert tab.get_by_role('button', name='로그인 유지', exact=True).count() == 0
    tab.get_by_role('button', name='확인하고 계속하기', exact=True).click()
    tab.get_by_text('로그인 후 8시간이 지나 로그아웃되었어요.', exact=True).wait_for()
    assert server.activity_count == 0
    checks.append('absolute_expiry_cannot_be_extended')
    ctx.close()

    server = Server(idle=4)
    server.offline_activity = True
    ctx = context(server)
    tab = page(ctx)
    tab.get_by_role('heading', name='로그인을 유지할까요?', exact=True).wait_for()
    tab.get_by_role('button', name='로그인 유지', exact=True).click()
    tab.get_by_role('alert').filter(has_text='검증용 연결 오류').wait_for()
    tab.get_by_text('30분 동안 활동이 없어 로그아웃되었어요.', exact=True).wait_for()
    checks.append('failed_keep_does_not_extend')
    ctx.close()

    server = Server(idle=3)
    server.stall_status = True
    ctx = context(server)
    tab = page(ctx)
    tab.get_by_text('30분 동안 활동이 없어 로그아웃되었어요.', exact=True).wait_for()
    checks.append('stalled_status_is_aborted_and_local_auth_expires')
    ctx.close()

    server = Server(idle=12)
    ctx = context(server)
    first, second = page(ctx), page(ctx)
    first.get_by_role('button', name='로그인 유지', exact=True).click()
    second.locator('.session-dialog[open]').wait_for(state='hidden')
    assert server.activity_count == 1
    first.get_by_role('button', name='로그아웃', exact=True).click()
    second.get_by_role('link', name='로그인', exact=True).wait_for()
    assert second.get_by_role('button', name='로그아웃', exact=True).count() == 0
    checks.append('cross_tab_keep_and_logout')
    ctx.close()
    browser.close()

assert not errors, errors
(OUT / 'browser-check.json').write_text(json.dumps({'checks': checks, 'errors': errors}, indent=2), encoding='utf-8')
print(json.dumps({'checks': checks, 'errors': errors}))
