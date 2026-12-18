from datetime import timedelta

from django.contrib.auth import authenticate, get_user_model
from django.db import transaction
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken, UntypedToken
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from django.conf import settings
from django.utils import timezone
from .models import LoginSession
from .session_policy import checked_session


def issue_tokens(user, session=None):
    now = timezone.now()
    if session is None:
        session = LoginSession.objects.create(user=user, created_at=now, last_activity_at=now,
            expires_at=now + timedelta(seconds=settings.AUTH_ABSOLUTE_TIMEOUT_SECONDS))
    refresh = RefreshToken.for_user(user)
    refresh['sid'] = str(session.pk)
    refresh['exp'] = min(refresh['exp'], int(session.expires_at.timestamp()))
    access = refresh.access_token
    access['exp'] = min(access['exp'], int(session.expires_at.timestamp()))
    OutstandingToken.objects.filter(jti=refresh['jti']).update(
        token=str(refresh), expires_at=session.expires_at)
    return str(access), str(refresh)


@transaction.atomic
def login_user(request, login_id, password):
    user = authenticate(request=request, username=login_id, password=password)
    if user is None or not user.is_active:
        raise AuthenticationFailed("아이디 또는 비밀번호를 확인해 주세요.")
    access, refresh = issue_tokens(user)
    return user, access, refresh


@transaction.atomic
def rotate_refresh(raw_token):
    try:
        refresh = RefreshToken(raw_token)
        # Serialize refresh consumption on PostgreSQL to prevent concurrent replay.
        OutstandingToken.objects.select_for_update().get(jti=refresh["jti"])
        refresh.check_blacklist()
        user = get_user_model().objects.filter(
            pk=refresh["user_id"], is_active=True,
        ).first()
        if user is None:
            raise AuthenticationFailed("다시 로그인해 주세요.")
        session = checked_session(refresh.get('sid'), user.pk, lock=True)
        refresh.blacklist()
        return issue_tokens(user, session)
    except (TokenError, KeyError, OutstandingToken.DoesNotExist) as exc:
        raise AuthenticationFailed("다시 로그인해 주세요.") from exc


def revoke_refresh(raw_token, expected_session=None):
    if not raw_token:
        return True
    try:
        # A rotated cookie may already be blacklisted; its signed session still needs revocation.
        token = UntypedToken(raw_token)
        if token.get('token_type') != 'refresh':
            return True
        if expected_session and str(token.get('sid')) != str(expected_session):
            return False
        if token.get('sid'):
            LoginSession.objects.filter(pk=token['sid'], user_id=token['user_id'],
                revoked_at__isnull=True).update(revoked_at=timezone.now())
        # Signature and expiry were checked above; skip only the old blacklist check.
        RefreshToken(raw_token, verify=False).blacklist()
    except TokenError:
        # Logout is idempotent, including expired or already revoked cookies.
        pass
    return True
