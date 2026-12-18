"""Member-entered profiles are separate from verified public disclosures."""

import uuid

from django.conf import settings
from django.core.validators import MaxLengthValidator, MinLengthValidator
from django.db import models


class LoginSession(models.Model):
    """Server-owned lifetime shared by a browser's rotating JWT family."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='login_sessions')
    created_at = models.DateTimeField()
    last_activity_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)


class AccountProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="account_profile",
    )
    nickname = models.CharField(max_length=20, validators=[MinLengthValidator(2)])
    nickname_changed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class MemberCompanyProfile(models.Model):
    class Industry(models.TextChoices):
        MOBILITY = "mobility", "자동차·모빌리티"
        ELECTRONICS = "electronics", "전기·전자·반도체"
        MACHINERY = "machinery", "기계·장비·로봇"
        MATERIALS = "materials", "소재·화학"
        ENERGY = "energy", "에너지·환경"
        SOFTWARE = "software", "IT·소프트웨어"
        HEALTHCARE = "healthcare", "바이오·헬스케어"
        CONSUMER = "consumer", "식품·소비재"
        CONSTRUCTION = "construction", "건설·인프라"
        SERVICES = "services", "유통·물류·서비스"
        OTHER = "other", "기타"
        UNKNOWN = "unknown", "잘 모르겠음"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="company_profile",
    )
    company = models.ForeignKey(
        "companies.Company", null=True, blank=True,
        on_delete=models.SET_NULL, related_name="member_profiles",
    )
    company_name = models.CharField(max_length=100)
    business_description = models.TextField(
        max_length=1000,
        validators=[MinLengthValidator(20), MaxLengthValidator(1000)],
    )
    industry = models.CharField(max_length=20, choices=Industry.choices)
    interests = models.CharField(max_length=200, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(industry__in=[
                    "mobility", "electronics", "machinery", "materials",
                    "energy", "software", "healthcare", "consumer",
                    "construction", "services", "other", "unknown",
                ]),
                name="member_company_valid_industry",
            ),
        ]


class SocialAccount(models.Model):
    class Provider(models.TextChoices):
        GOOGLE = "google", "Google"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name="social_accounts",
    )
    provider = models.CharField(max_length=20, choices=Provider.choices)
    provider_subject = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "provider_subject"],
                name="unique_social_provider_subject",
            ),
            models.CheckConstraint(
                condition=models.Q(provider="google"),
                name="social_provider_google",
            ),
        ]
