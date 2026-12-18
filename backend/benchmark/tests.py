from datetime import datetime, timezone as datetime_timezone
from threading import Event, Thread
from unittest import skipUnless
from unittest.mock import Mock, patch
import os

from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import MemberCompanyProfile
from accounts.services import issue_tokens
from industry_radar.ai_client import AIError
from .models import AIUsageEvent, MemberAnalysis
from .services import (
    FIELDS, MemberAIError, daily_usage, profile_hash,
    run_member_analysis,
)


DESCRIPTION = (
    '자동차 부품사에 금속 정밀가공 부품을 공급합니다. '
    '정밀 절삭과 품질 검사 역량이 있습니다. 로봇 부품 분야를 검토하고 싶습니다.'
)


def create_profile(user):
    return MemberCompanyProfile.objects.create(
        user=user, company_name='테스트 정밀', industry='machinery',
        business_description=DESCRIPTION, interests='로봇 부품',
    )


def result_data():
    data = {field: [] for field in FIELDS}
    data['current_business'] = [{
        'value': '자동차 부품용 금속 정밀가공 부품 공급',
        'quote': '자동차 부품사에 금속 정밀가공 부품을 공급합니다.',
    }]
    data['plans'] = [{'value': '로봇 부품 검토', 'quote': '로봇 부품 분야를 검토하고 싶습니다.'}]
    data['missing_information'] = []
    return data


def fake_client():
    client = Mock(
        base='https://example.test/v1', responses=False, model='test-llm',
        embedding_model='test-embedding',
    )
    client.extract.return_value = (result_data(), {'seconds': 0.01, 'usage': {}})
    client.embed.return_value = ([0.1] * 1536, {'seconds': 0.01, 'usage': {}})
    return client


@override_settings(AI_DAILY_LIMITS_ENABLED=True, MEMBER_AI_ANALYSES_PER_DAY=2)
class MemberAnalysisAPITests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='member')
        self.profile = create_profile(self.user)
        self.client = APIClient()
        self.client.credentials(
            HTTP_AUTHORIZATION='Bearer ' + issue_tokens(self.user)[0],
        )
        self.url = '/api/benchmark/me/analysis/'
        self.provider = fake_client()
        self.patch = patch('benchmark.services.GMSClient', return_value=self.provider)
        self.constructor = self.patch.start()
        self.addCleanup(self.patch.stop)

    def post(self, **changes):
        data = {'expected_profile_hash': profile_hash(self.profile),
                'external_ai_consent': True, **changes}
        return self.client.post(self.url, data, format='json')

    def test_anonymous_get_and_post_are_401_without_calls(self):
        self.client.credentials()
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(self.post().status_code, 401)
        self.constructor.assert_not_called()

    def test_get_prepares_hash_without_ai_or_usage(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'not_started')
        self.assertEqual(response.data['profile_hash'], profile_hash(self.profile))
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.constructor.assert_not_called()
        self.assertFalse(AIUsageEvent.objects.exists())

    def test_company_missing_get_state_and_post_409(self):
        other = get_user_model().objects.create_user(username='no-profile')
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(self.url).data['status'], 'profile_required')
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['error']['code'], 'company_profile_required')
        self.constructor.assert_not_called()

    def test_explicit_consent_and_strict_body(self):
        for changes in ({'external_ai_consent': False}, {'user_id': self.user.pk},
                        {'expected_profile_hash': 'invalid'}):
            self.assertEqual(self.post(**changes).status_code, 400)
        self.constructor.assert_not_called()

    def test_stale_client_hash_is_rejected_before_calls(self):
        self.assertEqual(self.post(expected_profile_hash='0' * 64).status_code, 409)
        self.constructor.assert_not_called()

    def test_success_then_cache_preserves_quota_and_private_fields(self):
        response = self.post()
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['status'], 'ready_for_comparison')
        snapshot = MemberAnalysis.objects.get()
        self.assertEqual(len(snapshot.embedding), 1536)
        self.assertNotIn('로봇', snapshot.feature_text)
        fact = snapshot.facts['current_business'][0]
        self.assertEqual(DESCRIPTION[fact['char_start']:fact['char_end']], fact['quote'])
        response = self.post()
        self.assertTrue(response.data['cache_hit'])
        self.assertEqual(MemberAnalysis.objects.count(), 1)
        self.assertEqual(AIUsageEvent.objects.count(), 1)
        self.assertEqual(self.provider.extract.call_count, 1)
        self.assertEqual(self.provider.embed.call_count, 1)
        sent = str(self.provider.extract.call_args.args[0])
        self.assertNotIn('test-secret', sent)
        self.assertNotIn('company_name', sent)
        self.assertNotIn('interests', sent)
        self.assertNotIn('embedding', response.data)

    def test_profile_put_does_not_call_ai(self):
        response = self.client.put('/api/accounts/me/company/', {
            'company_name': '새 이름', 'business_description': DESCRIPTION,
            'industry': 'machinery', 'interests': '스마트팩토리',
        }, format='json')
        self.assertEqual(response.status_code, 200)
        self.constructor.assert_not_called()

    def test_interest_only_edit_reuses_features_without_new_usage(self):
        self.post()
        self.profile.interests = '스마트팩토리'
        self.profile.save()
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['cache_hit'])
        self.assertEqual(MemberAnalysis.objects.count(), 2)
        self.assertEqual(AIUsageEvent.objects.count(), 1)
        self.assertEqual(self.provider.extract.call_count, 1)

    def test_description_edit_marks_result_stale_and_requires_new_run(self):
        self.post()
        self.profile.business_description += ' 산업용 센서도 공급합니다.'
        self.profile.save()
        self.assertEqual(self.client.get(self.url).data['status'], 'stale')
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.provider.extract.call_count, 2)

    def test_citation_failure_saves_failure_and_does_not_embed(self):
        result = result_data()
        result['current_business'][0]['quote'] = '입력하지 않은 기술'
        self.provider.extract.return_value = (result, {})
        response = self.post()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data['error']['code'], 'citation_validation_failed')
        self.provider.embed.assert_not_called()
        self.assertEqual(MemberAnalysis.objects.get().status, 'failed')
        self.assertEqual(AIUsageEvent.objects.get().actual_calls, 1)

    def test_needs_information_skips_embedding_and_is_cached(self):
        result = {field: [] for field in FIELDS}
        result['missing_information'] = ['현재 공급 제품을 알려 주세요.']
        self.provider.extract.return_value = (result, {})
        response = self.post()
        self.assertEqual(response.data['status'], 'needs_more_information')
        self.provider.embed.assert_not_called()
        self.assertTrue(self.post().data['cache_hit'])

    def test_provider_timeout_is_uncertain_without_retry(self):
        self.provider.extract.side_effect = AIError('AI_TIMEOUT_NO_RETRY')
        response = self.post()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.data['error']['code'], 'ai_timeout')
        self.assertEqual(AIUsageEvent.objects.get().status, 'uncertain')
        self.assertEqual(self.provider.extract.call_count, 1)

    def test_manual_retry_after_embedding_failure_reuses_extraction(self):
        self.provider.embed.side_effect = AIError('AI_HTTP_401_NO_RETRY')
        self.assertEqual(self.post().status_code, 503)
        self.provider.embed.side_effect = None
        self.assertEqual(self.post().status_code, 200)
        self.assertEqual(self.provider.extract.call_count, 1)
        self.assertEqual(self.provider.embed.call_count, 2)
        self.assertEqual(list(AIUsageEvent.objects.order_by('pk').values_list(
            'actual_calls', flat=True,
        )), [2, 1])

    @override_settings(MEMBER_AI_ANALYSES_PER_DAY=0)
    def test_quota_blocks_before_provider_calls(self):
        response = self.post()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.data['error']['code'], 'ai_quota_exceeded')
        self.provider.extract.assert_not_called()
        self.assertFalse(AIUsageEvent.objects.exists())

    @override_settings(AI_DAILY_LIMITS_ENABLED=False, MEMBER_AI_ANALYSES_PER_DAY=0)
    def test_project_mode_does_not_limit_company_analysis(self):
        status = self.client.get(self.url)
        self.assertTrue(status.data['can_run'])
        self.assertFalse(status.data['quota']['enabled'])
        self.assertIsNone(status.data['quota']['remaining'])
        self.assertEqual(self.post().status_code, 200)

    def test_cached_success_works_with_exhausted_quota(self):
        self.post()
        with override_settings(MEMBER_AI_ANALYSES_PER_DAY=0):
            self.assertTrue(self.post().data['cache_hit'])

    def test_cached_success_is_available_during_other_paid_request(self):
        self.post()
        AIUsageEvent.objects.create(
            user=self.user, request_key='other-active', operation='rag',
            reserved_calls=2,
        )
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data['cache_hit'])
        self.assertEqual(self.provider.extract.call_count, 1)

    def test_other_users_result_is_not_visible_or_reused(self):
        self.post()
        other = get_user_model().objects.create_user(username='other')
        other_profile = create_profile(other)
        self.client.force_authenticate(other)
        response = self.client.get(self.url)
        self.assertIsNone(response.data['analysis_id'])
        self.assertEqual(self.post(expected_profile_hash=profile_hash(other_profile)).status_code, 200)
        self.assertEqual(self.provider.extract.call_count, 2)

    def test_running_reservation_blocks_all_new_paid_requests(self):
        AIUsageEvent.objects.create(
            user=self.user, request_key='active', operation='rag', reserved_calls=2,
        )
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data['error']['code'], 'analysis_in_progress')
        self.provider.extract.assert_not_called()

    def test_profile_change_during_call_does_not_publish_as_current(self):
        def extract(*args):
            self.profile.business_description += ' 입력 변경.'
            self.profile.save()
            return result_data(), {}
        self.provider.extract.side_effect = extract
        response = self.post()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'stale')
        self.assertEqual(self.client.get(self.url).data['status'], 'stale')
        analysis = MemberAnalysis.objects.get()
        self.assertEqual(analysis.validation['source_input']['business_description'], DESCRIPTION)

    def test_restored_profile_uses_matching_previous_result(self):
        first = self.post().data['analysis_id']
        self.profile.business_description += ' 산업용 센서도 공급합니다.'
        self.profile.save()
        self.post()
        self.profile.business_description = DESCRIPTION
        self.profile.save()
        response = self.client.get(self.url)
        self.assertEqual(response.data['status'], 'ready_for_comparison')
        self.assertEqual(response.data['analysis_id'], first)

    def test_kst_daily_window_does_not_use_utc_midnight(self):
        today = AIUsageEvent.objects.create(
            user=self.user, request_key='kst-today', reserved_calls=2, status='failed',
        )
        yesterday = AIUsageEvent.objects.create(
            user=self.user, request_key='kst-yesterday', reserved_calls=2, status='failed',
        )
        AIUsageEvent.objects.filter(pk=today.pk).update(created_at=datetime(
            2026, 12, 13, 16, 0, tzinfo=datetime_timezone.utc,
        ))
        AIUsageEvent.objects.filter(pk=yesterday.pk).update(created_at=datetime(
            2026, 12, 13, 14, 59, tzinfo=datetime_timezone.utc,
        ))
        with patch('benchmark.services.timezone.now', return_value=datetime(
            2026, 12, 14, 0, 30, tzinfo=datetime_timezone.utc,
        )):
            self.assertEqual(daily_usage(self.user)['used'], 1)


@skipUnless(connection.vendor == 'postgresql', 'Requires PostgreSQL row locks')
class MemberAnalysisConcurrencyTests(TransactionTestCase):
    def test_second_request_does_not_start_another_provider_call(self):
        user = get_user_model().objects.create_user(username='concurrent')
        profile = create_profile(user)
        started, release = Event(), Event()
        client = fake_client()
        errors = []

        def extract(*args):
            started.set()
            if not release.wait(10):
                raise RuntimeError('Test worker was not released')
            return result_data(), {}

        client.extract.side_effect = extract

        def worker():
            try:
                run_member_analysis(user, profile_hash(profile))
            except Exception as error:
                errors.append(error)
            finally:
                connections.close_all()

        with patch('benchmark.services.GMSClient', return_value=client):
            thread = Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(started.wait(10))
                with self.assertRaises(MemberAIError) as raised:
                    run_member_analysis(user, profile_hash(profile))
                self.assertEqual(raised.exception.error_code, 'analysis_in_progress')
            finally:
                release.set()
                thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(client.extract.call_count, 1)
        self.assertEqual(AIUsageEvent.objects.count(), 1)


@skipUnless(os.getenv('RUN_GMS_MEMBER_SMOKE') == '1', 'Paid GMS smoke is opt-in')
class GMSMemberSmokeTests(TestCase):
    def test_synthetic_profile_live_analysis(self):
        user = get_user_model().objects.create_user(username='synthetic-gms-test')
        profile = create_profile(user)
        result = run_member_analysis(user, profile_hash(profile))
        self.assertEqual(result['status'], 'ready_for_comparison')
        self.assertEqual(MemberAnalysis.objects.get().embedding_dimensions, 1536)
