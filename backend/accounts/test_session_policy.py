from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .models import LoginSession
from .services import issue_tokens


class SessionPolicyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(username='sessionmember', password='Session-Test!123')
        self.client = APIClient(enforce_csrf_checks=True)
        csrf = self.client.get('/api/accounts/csrf/').data['csrf_token']
        self.login = self.client.post('/api/accounts/login/', {
            'login_id': 'sessionmember', 'password': 'Session-Test!123'},
            format='json', HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(self.login.status_code, 200)
        self.csrf = self.login.data['csrf_token']
        self.token = self.login.data['access']
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + self.token)
        self.session = LoginSession.objects.get(user=self.user)

    def post(self, path, data=None):
        return self.client.post('/api/accounts/' + path + '/', data or {}, format='json',
                                HTTP_X_CSRFTOKEN=self.csrf)

    def test_login_has_server_deadlines_and_tokens_share_one_session(self):
        self.assertEqual(self.session.expires_at - self.session.created_at, timedelta(hours=8))
        payload = self.login.data['session']
        self.assertEqual(payload['warning_seconds'], 60)
        self.assertEqual(payload['id'], str(self.session.pk))
        self.assertEqual(AccessToken(self.token)['sid'], str(self.session.pk))
        refresh = RefreshToken(self.client.cookies[settings.JWT_REFRESH_COOKIE_NAME].value)
        self.assertEqual(refresh['sid'], str(self.session.pk))

    def test_idle_timeout_rejects_access_and_refresh_at_the_boundary(self):
        LoginSession.objects.filter(pk=self.session.pk).update(last_activity_at=timezone.now() - timedelta(minutes=30))
        response = self.client.get('/api/accounts/me/')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.data['error']['code'], 'session_idle_expired')
        response = self.post('token/refresh')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.cookies[settings.JWT_REFRESH_COOKIE_NAME]['max-age'], 0)
        self.assertEqual(self.post('session/activity').status_code, 401)

    def test_activity_renews_idle_but_never_absolute_deadline(self):
        original = self.session.expires_at
        LoginSession.objects.filter(pk=self.session.pk).update(last_activity_at=timezone.now() - timedelta(minutes=29))
        response = self.post('session/activity')
        self.assertEqual(response.status_code, 200)
        self.session.refresh_from_db()
        self.assertLess(timezone.now() - self.session.last_activity_at, timedelta(seconds=2))
        self.assertEqual(self.session.expires_at, original)

    def test_background_reads_and_refresh_do_not_renew_idle(self):
        before = timezone.now() - timedelta(minutes=12)
        LoginSession.objects.filter(pk=self.session.pk).update(last_activity_at=before)
        self.assertEqual(self.client.get('/api/accounts/me/').status_code, 200)
        self.assertEqual(self.client.get('/api/accounts/session/').status_code, 200)
        refreshed = self.post('token/refresh')
        self.assertEqual(refreshed.status_code, 200)
        self.session.refresh_from_db()
        self.assertEqual(self.session.last_activity_at, before)
        self.assertEqual(AccessToken(refreshed.data['access'])['sid'], str(self.session.pk))

    def test_eight_hour_limit_rejects_even_a_recently_active_session(self):
        LoginSession.objects.filter(pk=self.session.pk).update(expires_at=timezone.now(), last_activity_at=timezone.now())
        for response in (self.client.get('/api/accounts/me/'), self.post('session/activity'), self.post('token/refresh')):
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.data['error']['code'], 'session_absolute_expired')

    def test_refresh_and_cookie_are_capped_at_original_absolute_deadline(self):
        deadline = timezone.now() + timedelta(seconds=90)
        LoginSession.objects.filter(pk=self.session.pk).update(expires_at=deadline)
        response = self.post('token/refresh')
        self.assertEqual(response.status_code, 200)
        refresh = RefreshToken(self.client.cookies[settings.JWT_REFRESH_COOKIE_NAME].value)
        self.assertLessEqual(refresh['exp'], int(deadline.timestamp()))
        self.assertLessEqual(AccessToken(response.data['access'])['exp'], int(deadline.timestamp()))
        self.assertLessEqual(int(response.cookies[settings.JWT_REFRESH_COOKIE_NAME]['max-age']), 90)

    def test_logout_revokes_access_and_does_not_revoke_another_device(self):
        other_access, _ = issue_tokens(self.user)
        self.assertEqual(self.post('logout', {'session_id': str(self.session.pk)}).status_code, 204)
        self.assertEqual(self.client.get('/api/accounts/me/').status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + other_access)
        self.assertEqual(self.client.get('/api/accounts/me/').status_code, 200)

    def test_old_tab_cannot_logout_a_new_cookie_session(self):
        _, refresh = issue_tokens(self.user)
        self.client.cookies[settings.JWT_REFRESH_COOKIE_NAME] = refresh
        response = self.post('logout', {'session_id': str(self.session.pk)})
        self.assertEqual(response.status_code, 204)
        self.assertNotIn(settings.JWT_REFRESH_COOKIE_NAME, response.cookies)
        self.assertIsNone(LoginSession.objects.get(pk=RefreshToken(refresh)['sid']).revoked_at)

    def test_logout_with_a_rotated_cookie_still_revokes_its_access_family(self):
        old_refresh = self.client.cookies[settings.JWT_REFRESH_COOKIE_NAME].value
        self.assertEqual(self.post('token/refresh').status_code, 200)
        self.client.cookies[settings.JWT_REFRESH_COOKIE_NAME] = old_refresh
        self.assertEqual(self.post('logout', {'session_id': str(self.session.pk)}).status_code, 204)
        self.assertEqual(self.client.get('/api/accounts/me/').status_code, 401)

    def test_legacy_or_foreign_session_claim_is_rejected(self):
        legacy = RefreshToken.for_user(self.user)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + str(legacy.access_token))
        self.assertEqual(self.client.get('/api/accounts/me/').status_code, 401)
        other = get_user_model().objects.create_user(username='other')
        foreign, _ = issue_tokens(other)
        forged = AccessToken(self.token)
        forged['sid'] = AccessToken(foreign)['sid']
        self.client.credentials(HTTP_AUTHORIZATION='Bearer ' + str(forged))
        self.assertEqual(self.client.get('/api/accounts/me/').status_code, 401)

    def test_activity_requires_csrf_and_rejects_client_deadlines(self):
        self.assertEqual(self.client.post('/api/accounts/session/activity/', {}, format='json').status_code, 403)
        before = self.session.last_activity_at
        self.assertEqual(self.post('session/activity', {'expires_at': '2099-01-01'}).status_code, 400)
        self.session.refresh_from_db()
        self.assertEqual(self.session.last_activity_at, before)
