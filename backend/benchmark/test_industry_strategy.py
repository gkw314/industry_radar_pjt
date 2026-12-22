from datetime import date, datetime
import hashlib
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import AccountProfile
from companies.models import Company
from industry_radar.models import BusinessReport, RevenueSegment, RevenueStructure, SourceBlock
from industry_radar.parsing import PARSER_VERSION


class IndustryStrategyTests(TestCase):
    url = '/api/benchmark/industry-strategy/'
    cutoff = '2026-06-01'

    def setUp(self):
        self.client = APIClient()
        self.user = get_user_model().objects.create_user(username='industry-owner')
        self.client.force_authenticate(self.user)
        self.company = Company.objects.create(
            corp_code='00126380', name='삼성전자', industry_code='264',
        )
        AccountProfile.objects.create(
            user=self.user, nickname='전략 담당', analysis_company=self.company,
        )
        self.report, block = self.make_report(
            self.company, 2024, 1, 'DS 부문은 메모리와 시스템 반도체를 생산합니다.',
        )
        structure = RevenueStructure.objects.create(
            report=self.report, period_start=date(2024, 1, 1), period_end=date(2024, 12, 31),
            period_kind='annual', accounting_scope='consolidated', accounting_basis='K-IFRS',
            classification_basis='business', currency='KRW', input_hash='0' * 64,
            review_status='approved',
        )
        self.segment = RevenueSegment.objects.create(
            structure=structure, label='DS 부문', revenue=100,
            evidence=[{'source_block_id': block.pk, 'quote': 'DS 부문은 메모리와 시스템 반도체를 생산합니다.'}],
        )
        self.peer = Company.objects.create(
            corp_code='00164779', name='반도체 비교 기업', industry_code='2612',
        )
        self.peer_report, self.peer_block = self.make_report(
            self.peer, 2024, 2, '고대역폭 메모리 사업과 생산 설비에 대한 공시입니다.',
        )

    def make_report(self, company, year, sequence, text):
        receipt = f'{year + 1}0320{sequence:06d}'
        report = BusinessReport.objects.create(
            company=company, fiscal_year=year, period_end=date(year, 12, 31),
            report_type='A001', rcept_no=receipt,
            filed_at=timezone.make_aware(datetime(year + 1, 3, 20)),
            source_url=f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}',
            active_parser_version=PARSER_VERSION,
        )
        body = (text + ' ') * 4
        block = SourceBlock.objects.create(
            report=report, parser_version=PARSER_VERSION, block_key='overview', order=1,
            kind='paragraph', section_path=['사업의 개요'], review_state='ready',
            text=body, text_sha256=hashlib.sha256(body.encode()).hexdigest(),
        )
        return report, block

    def preview(self, **params):
        return self.client.get(self.url, {'as_of': self.cutoff, **params})

    def payload(self, preview):
        return {'as_of': self.cutoff, 'segment_id': self.segment.pk,
                'analysis_version': preview['analysis_version'], 'external_ai_consent': True}

    def test_uses_selected_segment_industry_and_same_report_year(self):
        outsider = Company.objects.create(corp_code='00000001', name='전자 회사', industry_code='264')
        older = Company.objects.create(corp_code='00000002', name='옛 보고서만 보유', industry_code='2611')
        self.make_report(outsider, 2024, 3, '전자제품 공시입니다.')
        self.make_report(older, 2023, 4, '반도체 공시입니다.')
        self.make_report(self.peer, 2025, 5, '다음 사업연도 반도체 공시입니다.')

        self.assertEqual(self.preview().data['segments'][0]['id'], self.segment.pk)
        response = self.preview(segment_id=self.segment.pk)
        self.assertEqual(response.status_code, 200, response.data)
        result = response.data
        self.assertEqual(result['status'], 'ready')
        self.assertEqual(result['industry']['code'], '261')
        self.assertEqual(result['fiscal_year'], 2024)
        self.assertEqual([item['id'] for item in result['peers']], [self.peer.pk])
        self.assertEqual({source['role'] for source in result['sources']}, {'peer', 'target'})

    def test_requires_owner_segment_and_explicit_industry_when_not_mapped(self):
        self.assertEqual(self.preview(segment_id=self.segment.pk + 100).status_code, 409)
        self.segment.label = '기타 부문'
        self.segment.save(update_fields=['label'])
        response = self.preview(segment_id=self.segment.pk)
        self.assertEqual(response.data['status'], 'industry_required')
        self.assertIsNone(response.data['analysis_version'])
        response = self.preview(segment_id=self.segment.pk, industry_code='2612')
        self.assertEqual(response.data['status'], 'ready')
        self.assertEqual(response.data['industry']['basis'], 'member_selected')

    def test_manual_scope_requires_a_matching_public_excerpt(self):
        missing = self.preview(business_name='확인되지 않은 사업', industry_code='2612')
        self.assertEqual(missing.data['status'], 'target_evidence_missing')
        matched = self.preview(business_name='시스템 반도체', industry_code='2612')
        self.assertEqual(matched.data['status'], 'ready')

    @patch('benchmark.dart_strategy.GMSClient')
    def test_no_peer_evidence_stops_generation(self, client):
        self.peer_block.review_state = 'quarantined'
        self.peer_block.save(update_fields=['review_state'])
        preview = self.preview(segment_id=self.segment.pk).data
        self.assertEqual(preview['status'], 'peer_evidence_missing')
        self.assertEqual(preview['peers'], [])
        self.assertIsNone(preview['analysis_version'])
        response = self.client.post(
            self.url, {**self.payload(preview), 'analysis_version': '0' * 64}, format='json',
        )
        self.assertEqual(response.data['error']['code'], 'peer_evidence_missing')
        client.assert_not_called()

    @patch('benchmark.dart_strategy.GMSClient')
    def test_strategy_requires_consent_and_current_preview(self, client):
        ready = self.preview(segment_id=self.segment.pk).data
        payload = self.payload(ready)
        blocked = self.client.post(
            self.url, {**payload, 'external_ai_consent': False}, format='json',
        )
        self.assertEqual(blocked.status_code, 400)
        stale = self.client.post(self.url, {**payload, 'analysis_version': '0' * 64}, format='json')
        self.assertEqual(stale.data['error']['code'], 'industry_analysis_changed')
        client.assert_not_called()

    @patch('benchmark.dart_strategy.GMSClient')
    def test_generates_once_and_preserves_both_sides_of_the_evidence(self, client):
        ready = self.preview(segment_id=self.segment.pk).data
        evidence = [{'source_id': source['id']} for source in ready['sources']]
        provider = client.return_value
        provider.model, provider.base = 'test-model', 'test-base'
        provider.extract.return_value = ({
            'existing_business_improvements': [],
            'new_business_opportunities': [{
                'title': '메모리 사업 검토', 'rationale': '두 공시의 생산 근거를 대조합니다.',
                'risks': [], 'next_steps': ['공급 사양 확인'], 'citations': evidence,
            }],
            'missing_data': [],
        }, {})
        first = self.client.post(self.url, self.payload(ready), format='json')
        self.assertEqual(first.status_code, 200, first.data)
        self.assertFalse(first.data['cache_hit'])
        quotes = first.data['new_business_opportunities'][0]['citations']
        self.assertEqual(
            [item['quote'] for item in quotes], [source['text'] for source in ready['sources']],
        )
        second = self.client.post(self.url, self.payload(ready), format='json')
        self.assertTrue(second.data['cache_hit'])
        self.assertEqual(second.data['strategy_id'], first.data['strategy_id'])
        provider.extract.assert_called_once()

    @patch('benchmark.dart_strategy.GMSClient')
    def test_rejects_strategy_without_peer_evidence(self, client):
        ready = self.preview(segment_id=self.segment.pk).data
        provider = client.return_value
        provider.model, provider.base = 'test-model', 'test-base'
        provider.extract.return_value = ({
            'existing_business_improvements': [],
            'new_business_opportunities': [{
                'title': '검토', 'rationale': '내 공시만 인용한 결과입니다.',
                'risks': [], 'next_steps': [],
                'citations': [{'source_id': ready['sources'][0]['id']}],
            }],
            'missing_data': [],
        }, {})
        response = self.client.post(self.url, self.payload(ready), format='json')
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.data['error']['code'], 'STRATEGY_INCOMPLETE_EVIDENCE')
