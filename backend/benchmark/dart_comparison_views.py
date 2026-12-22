from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError
from rest_framework.generics import ListCreateAPIView, RetrieveAPIView
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.serializers import StrictSerializer
from companies.models import Company
from common.pagination import PublicPagination
from .dart_comparison import compare_companies
from .dart_strategy import StrategyRequestBlocked, attempt_details, run_strategy
from .models import AIUsageEvent, SavedComparisonReport
from .services import hashed
from industry_radar.ai_client import AIError


class DartComparisonQuery(StrictSerializer):
    company_id = serializers.IntegerField(min_value=1)
    peer_id = serializers.IntegerField(min_value=1)
    year = serializers.IntegerField(min_value=2015, max_value=9999, required=False)
    scope = serializers.ChoiceField(choices=['CFS', 'OFS'], required=False)
    as_of = serializers.DateField(default=timezone.localdate)

    def validate(self, attrs):
        if attrs['company_id'] == attrs['peer_id']:
            raise serializers.ValidationError({'peer_id': '비교할 다른 기업을 골라 주세요.'})
        if attrs['as_of'] > timezone.localdate():
            raise serializers.ValidationError({'as_of': '미래 기준일은 사용할 수 없습니다.'})
        return attrs


class DartComparisonView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        query = DartComparisonQuery(data=request.query_params)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        comparison = comparison_for_query(params)
        return Response({**comparison, 'comparison_version': hashed(comparison)})


def comparison_for_query(params):
    company = get_object_or_404(Company, pk=params['company_id'])
    peer = get_object_or_404(Company, pk=params['peer_id'])
    return compare_companies(company, peer, params.get('year'), params.get('scope'), params['as_of'])


class SaveComparisonInput(DartComparisonQuery):
    as_of = serializers.DateField()
    comparison_version = serializers.RegexField(r'\A[0-9a-f]{64}\Z')
    strategy_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)


class SavedComparisonOutput(serializers.Serializer):
    id = serializers.IntegerField()
    company_name = serializers.CharField(source='comparison.company.name')
    peer_name = serializers.CharField(source='comparison.peer.name')
    fiscal_year = serializers.IntegerField(source='comparison.fiscal_year', allow_null=True)
    scope = serializers.CharField(source='comparison.scope', allow_null=True)
    as_of = serializers.CharField(source='comparison.as_of')
    created_at = serializers.DateTimeField()


class SavedComparisonDetailOutput(SavedComparisonOutput):
    comparison = serializers.JSONField()
    strategy = serializers.JSONField(allow_null=True)


class SavedComparisonList(ListCreateAPIView):
    permission_classes = [IsAuthenticated]
    pagination_class = PublicPagination
    serializer_class = SavedComparisonOutput

    def get_queryset(self):
        return SavedComparisonReport.objects.filter(user=self.request.user).order_by('-created_at', '-pk')

    def create(self, request, *args, **kwargs):
        query = SaveComparisonInput(data=request.data)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        comparison = comparison_for_query(params)
        version = hashed(comparison)
        if version != params['comparison_version']:
            return Response(
                {'error': {'code': 'comparison_changed', 'message': '공시 자료가 바뀌었어요. 비교를 다시 실행해 주세요.'}},
                status=status.HTTP_409_CONFLICT,
            )

        event = get_object_or_404(
            AIUsageEvent, pk=params['strategy_id'], user=request.user,
            operation='dart_strategy', status=AIUsageEvent.Status.SUCCEEDED,
        )
        strategy = event.response_cache
        if strategy.get('comparison_version') != version:
            raise ValidationError({'strategy_id': '현재 비교 조건의 AI 분석을 선택해 주세요.'})

        with transaction.atomic():
            report, created = SavedComparisonReport.objects.select_for_update().get_or_create(
                user=request.user, comparison_version=version,
                defaults={'comparison': comparison, 'strategy': strategy},
            )
            if not created and report.strategy != strategy:
                report.strategy = strategy
                report.save(update_fields=['strategy'])
        return Response(
            self.get_serializer(report).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class SavedComparisonDetail(RetrieveAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = SavedComparisonDetailOutput

    def get_queryset(self):
        return SavedComparisonReport.objects.filter(user=self.request.user)


class DartStrategyInput(DartComparisonQuery):
    retry_event_id = serializers.IntegerField(min_value=1, required=False)
    external_ai_consent = serializers.BooleanField()
    comparison_version = serializers.RegexField(r'\A[0-9a-f]{64}\Z', required=False)

    def validate_external_ai_consent(self, value):
        if not value:
            raise serializers.ValidationError('공시 근거의 외부 AI 전송에 동의해 주세요.')
        return value


class DartStrategyView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DartStrategyInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data
        company = get_object_or_404(Company, pk=params['company_id'])
        peer = get_object_or_404(Company, pk=params['peer_id'])
        return strategy_response(request.user, run_strategy, company, peer, params)


def strategy_response(user, run, *args):
    try:
        response = Response(run(user, *args))
    except StrategyRequestBlocked as error:
        response = Response({'error': {'code': error.error_code, 'message': str(error.detail),
                                       'fields': {}}, 'attempt': error.attempt}, status=409)
    except AIError as error:
        code = str(error)
        response = Response({'error': {'code': code, 'message': '전략 분석을 검증하지 못했습니다.', 'fields': {}}},
                            status=502 if code.startswith('STRATEGY_') else 504 if 'TIMEOUT' in code else 503)
        event = AIUsageEvent.objects.filter(
            user=user, operation='dart_strategy',
            pk=getattr(error, 'strategy_attempt_id', None),
        ).first()
        if event:
            response.data['attempt'] = attempt_details(event)
    response['Cache-Control'] = 'no-store'
    return response
