from datetime import timedelta
from uuid import UUID

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import LoginSession


class SessionExpired(AuthenticationFailed):
    def __init__(self, reason):
        self.error_code = reason
        super().__init__('로그인 유지 시간이 끝났습니다. 다시 로그인해 주세요.')


def checked_session(session_id, user_id, *, lock=False):
    try:
        session_id = UUID(str(session_id))
    except (ValueError, TypeError, AttributeError):
        raise SessionExpired('session_invalid') from None
    rows = LoginSession.objects.select_for_update() if lock else LoginSession.objects
    session = rows.filter(pk=session_id, user_id=user_id, revoked_at__isnull=True).first()
    if session is None:
        raise SessionExpired('session_invalid')
    now = timezone.now()
    if now >= session.expires_at:
        raise SessionExpired('session_absolute_expired')
    if now >= session.last_activity_at + timedelta(seconds=settings.AUTH_IDLE_TIMEOUT_SECONDS):
        raise SessionExpired('session_idle_expired')
    return session


def session_payload(session):
    return {
        'id': str(session.pk),
        'server_now': timezone.now().isoformat(),
        'idle_expires_at': (session.last_activity_at + timedelta(
            seconds=settings.AUTH_IDLE_TIMEOUT_SECONDS)).isoformat(),
        'absolute_expires_at': session.expires_at.isoformat(),
        'warning_seconds': settings.AUTH_SESSION_WARNING_SECONDS,
    }


class SessionJWTAuthentication(JWTAuthentication):
    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        checked_session(validated_token.get('sid'), user.pk)
        return user
