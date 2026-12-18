import secrets

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers

from .models import AccountProfile, MemberCompanyProfile

User = get_user_model()


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({
                    key: ["허용하지 않는 항목입니다."] for key in sorted(unknown)
                })
        return super().to_internal_value(data)


class SignupSerializer(StrictSerializer):
    login_id = serializers.RegexField(
        regex=r"\A[a-z0-9]+\Z",
        max_length=150,
        trim_whitespace=False,
        error_messages={
            "blank": "아이디를 입력해 주세요.",
            "required": "아이디를 입력해 주세요.",
            "invalid": "영문 소문자와 숫자만 사용해 주세요.",
            "max_length": "아이디는 최대 150자까지 입력할 수 있습니다.",
        },
    )
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)
    password_confirm = serializers.CharField(write_only=True, trim_whitespace=False, max_length=128)
    email = serializers.EmailField(max_length=254)

    def validate_login_id(self, value):
        if User.objects.filter(username=value).exists():
            raise serializers.ValidationError("이미 존재하는 아이디입니다.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs["password_confirm"]:
            raise serializers.ValidationError({"password_confirm": ["비밀번호가 일치하지 않습니다."]})
        candidate = User(username=attrs["login_id"], email=attrs["email"])
        try:
            validate_password(attrs["password"], candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs

    def create(self, validated_data):
        data = dict(validated_data)
        data.pop("password_confirm")
        data["username"] = data.pop("login_id")
        nickname = "탐색자_" + secrets.token_hex(4)
        try:
            with transaction.atomic():
                user = User.objects.create_user(**data)
                AccountProfile.objects.create(user=user, nickname=nickname)
        except IntegrityError as exc:
            if not User.objects.filter(username=data["username"]).exists():
                raise
            raise serializers.ValidationError(
                {"login_id": ["이미 존재하는 아이디입니다."]},
            ) from exc
        return user


class LoginSerializer(StrictSerializer):
    login_id = serializers.CharField(max_length=150)
    password = serializers.CharField(trim_whitespace=False, max_length=128, write_only=True)


class EmptySerializer(StrictSerializer):
    pass


class LogoutSerializer(StrictSerializer):
    session_id = serializers.UUIDField(required=False)


class NicknameSerializer(StrictSerializer):
    nickname = serializers.CharField(min_length=2, max_length=20)


class CompanyProfileSerializer(StrictSerializer):
    company_name = serializers.CharField(max_length=100)
    business_description = serializers.CharField(min_length=20, max_length=1000)
    industry = serializers.ChoiceField(choices=MemberCompanyProfile.Industry.choices)
    interests = serializers.CharField(max_length=200, allow_blank=True, default="")


class UserSerializer(serializers.ModelSerializer):
    login_id = serializers.CharField(source="username", read_only=True)
    nickname = serializers.SerializerMethodField()
    can_change_nickname = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "login_id", "email", "nickname", "can_change_nickname"]

    def get_can_change_nickname(self, user):
        return not AccountProfile.objects.filter(
            user=user, nickname_changed_at__isnull=False,
        ).exists()

    def get_nickname(self, user):
        try:
            return user.account_profile.nickname
        except AccountProfile.DoesNotExist:
            return None
