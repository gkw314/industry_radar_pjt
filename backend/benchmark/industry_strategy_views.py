from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.serializers import StrictSerializer

from .dart_comparison_views import strategy_response
from .industry_strategy import industry_preview, run_industry_strategy
from .services import hashed


class IndustryStrategyQuery(StrictSerializer):
    segment_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    business_name = serializers.CharField(min_length=2, max_length=200, required=False)
    industry_code = serializers.RegexField(r'\A[A-Za-z0-9]{2,16}\Z', required=False)
    as_of = serializers.DateField(default=timezone.localdate)

    def validate(self, attrs):
        if attrs['as_of'] > timezone.localdate():
            raise serializers.ValidationError({'as_of': '미래 기준일은 사용할 수 없습니다.'})
        if 'segment_id' in attrs and 'business_name' in attrs:
            raise serializers.ValidationError('사업부 선택과 사업명 직접 입력 중 하나를 사용해 주세요.')
        if 'business_name' in attrs and 'industry_code' not in attrs:
            raise serializers.ValidationError({'industry_code': '직접 입력할 때는 산업 코드를 확인해 주세요.'})
        if 'industry_code' in attrs and not {'segment_id', 'business_name'} & attrs.keys():
            raise serializers.ValidationError('분석할 사업부문 또는 사업명을 선택해 주세요.')
        return attrs


class IndustryStrategyInput(IndustryStrategyQuery):
    analysis_version = serializers.RegexField(r'\A[0-9a-f]{64}\Z')
    external_ai_consent = serializers.BooleanField()
    retry_event_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)

    def validate_external_ai_consent(self, value):
        if not value:
            raise serializers.ValidationError('공시 근거의 외부 AI 전송에 동의해 주세요.')
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not {'segment_id', 'business_name'} & attrs.keys():
            raise serializers.ValidationError('분석할 사업부문을 선택해 주세요.')
        return attrs


class IndustryStrategyView(APIView):
    permission_classes = [IsAuthenticated]

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response['Cache-Control'] = 'no-store'
        return response

    def get(self, request):
        serializer = IndustryStrategyQuery(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        context, sources = industry_preview(request.user, serializer.validated_data)
        version = None
        if context['status'] == 'ready':
            version = hashed({'context': context, 'sources': sources})
        return Response({**context, 'sources': sources, 'analysis_version': version})

    def post(self, request):
        serializer = IndustryStrategyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        return strategy_response(request.user, run_industry_strategy, serializer.validated_data)
