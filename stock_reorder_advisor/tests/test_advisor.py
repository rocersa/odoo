# -*- coding: utf-8 -*-

import os
from unittest.mock import Mock, patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from odoo.addons.stock_reorder_advisor.models.reorder_advisor_client import (
    ReorderAdvisorClient,
    ReorderAdvisorError,
)


@tagged('post_install', '-at_install')
class TestAdvisorClient(TransactionCase):

    def test_run_ids_are_unique(self):
        self.assertNotEqual(ReorderAdvisorClient.new_run_id(), ReorderAdvisorClient.new_run_id())

    def test_request_run_sends_bearer_and_returns_json(self):
        client = ReorderAdvisorClient('https://advisor.example', token='sekret', max_retries=0)
        fake = Mock()
        fake.status_code = 200
        fake.json.return_value = {'runId': 'r1', 'status': 'succeeded'}
        with patch('requests.request', return_value=fake) as request:
            result = client.request_run({'runId': 'r1'})
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual(
            request.call_args.kwargs['headers']['Authorization'],
            'Bearer sekret',
        )
        self.assertEqual(request.call_args.args[0], 'POST')

    def test_retries_on_5xx_then_succeeds(self):
        client = ReorderAdvisorClient('https://advisor.example', max_retries=2, backoff=0)
        good = Mock()
        good.status_code = 200
        good.json.return_value = {'status': 'succeeded'}
        bad = Mock()
        bad.status_code = 502
        bad.text = 'bad gateway'
        with patch('requests.request', side_effect=[bad, good]) as request:
            result = client.get_run('r1')
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual(request.call_count, 2)

    def test_does_not_retry_client_errors(self):
        client = ReorderAdvisorClient('https://advisor.example', max_retries=2, backoff=0)
        bad = Mock()
        bad.status_code = 404
        bad.text = 'not found'
        with patch('requests.request', return_value=bad) as request:
            with self.assertRaises(ReorderAdvisorError):
                client.get_run('r1')
        self.assertEqual(request.call_count, 1)

    def test_raises_on_non_json_response(self):
        client = ReorderAdvisorClient('https://advisor.example', max_retries=0)
        fake = Mock()
        fake.status_code = 200
        fake.json.side_effect = ValueError('not json')
        with patch('requests.request', return_value=fake):
            with self.assertRaises(ReorderAdvisorError):
                client.get_run('r1')


@tagged('post_install', '-at_install')
class TestAdvisorOrchestration(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.reorder_country_code = 'AU'
        cls.warehouse = cls.env.ref('stock.warehouse0')
        cls.product = cls.env['product.product'].create({
            'name': 'Advisor Product',
            'type': 'consu',
            'is_storable': True,
            'default_code': 'ADV-1',
        })
        cls.orderpoint = cls.env['stock.warehouse.orderpoint'].create({
            'product_id': cls.product.id,
            'location_id': cls.warehouse.lot_stock_id.id,
            'product_min_qty': 1.0,
            'product_max_qty': 4.0,
        })

    # -- demand events -----------------------------------------------------
    def test_build_demand_events_aggregates_by_date(self):
        now = fields.Datetime.now()
        history = [
            {'date': now, 'qty': 10.0, 'origin': 'SO1'},
            {'date': now, 'qty': 5.0, 'origin': 'SO2'},
        ]
        with patch.object(type(self.product), '_get_demand_history', return_value=history):
            events = self.env['stock.warehouse.orderpoint']._build_demand_events(self.env.company)
        events = events.filtered(lambda event: event.product_id == self.product)
        self.assertEqual(len(events), 1)
        self.assertEqual(events.quantity, 15.0)
        self.assertEqual(events.country_code, 'AU')

    def test_build_demand_events_is_idempotent(self):
        now = fields.Datetime.now()
        history = [{'date': now, 'qty': 10.0, 'origin': 'SO1'}]
        Orderpoint = self.env['stock.warehouse.orderpoint']
        with patch.object(type(self.product), '_get_demand_history', return_value=history):
            Orderpoint._build_demand_events(self.env.company)
            Orderpoint._build_demand_events(self.env.company)
        count = self.env['stock.reorder.demand.event'].search_count([
            ('product_id', '=', self.product.id),
        ])
        self.assertEqual(count, 1)

    # -- snapshot ----------------------------------------------------------
    def test_snapshot_carries_orderpoint_and_demand(self):
        now = fields.Datetime.now()
        history = [{'date': now, 'qty': 3.0, 'origin': 'SO1'}]
        Orderpoint = self.env['stock.warehouse.orderpoint']
        with patch.object(type(self.product), '_get_demand_history', return_value=history):
            Orderpoint._build_demand_events(self.env.company)
            snapshot = Orderpoint._build_advisor_snapshot(self.env.company, 'run-abc')
        self.assertEqual(snapshot['runId'], 'run-abc')
        self.assertEqual(snapshot['country'], 'AU')
        self.assertEqual(snapshot['analysisDays'], 365)
        orderpoint_rows = [
            row for row in snapshot['orderpoints'] if row['productKey'] == 'ADV-1'
        ]
        self.assertEqual(len(orderpoint_rows), 1)
        demand_rows = [
            row for row in snapshot['demandEvents'] if row['productKey'] == 'ADV-1'
        ]
        self.assertEqual(len(demand_rows), 1)
        self.assertEqual(demand_rows[0]['qty'], 3.0)

    # -- run orchestration -------------------------------------------------
    def _suggestion_result(self, run_id):
        return {
            'runId': run_id,
            'status': 'succeeded',
            'modelVersion': 'pooled-shrinkage-v1',
            'suggestions': [{
                'orderpointId': self.orderpoint.id,
                'productKey': 'ADV-1',
                'demandPattern': 'intermittent',
                'leadTimeDemand': 2.0,
                'leadTimeDemandStd': 1.0,
                'safetyStock': 1.5,
                'suggestedMin': 3.5,
                'suggestedMax': 10.0,
                'suggestedOrderQty': 6.0,
                'confidence': 0.5,
                'evidence': {'annualDemand': 40.0, 'countriesContributing': ['US']},
            }],
        }

    def test_request_advisor_run_ingests_suggestions(self):
        Orderpoint = self.env['stock.warehouse.orderpoint']
        with patch.dict(os.environ, {
            'REORDER_ADVISOR_ENDPOINT_URL': 'https://advisor.example',
            'REORDER_ADVISOR_API_TOKEN': 'sekret',
        }), patch.object(ReorderAdvisorClient, 'request_run', return_value={'status': 'succeeded'}), \
                patch.object(ReorderAdvisorClient, 'get_run', side_effect=lambda run_id: self._suggestion_result(run_id)):
            run = Orderpoint._request_advisor_run()

        self.assertEqual(run.status, 'succeeded')
        self.assertEqual(run.model_version, 'pooled-shrinkage-v1')
        self.assertTrue(self.orderpoint.advisor_suggestion_id)
        self.assertEqual(self.orderpoint.advisor_suggested_min_qty, 3.5)
        self.assertFalse(self.orderpoint.advisor_stale)

    def test_request_advisor_run_failure_marks_previous_stale(self):
        Orderpoint = self.env['stock.warehouse.orderpoint']
        Run = self.env['stock.reorder.advisor.run']
        # A previous successful run produced the current suggestion.
        prev_run = Run.create({
            'run_id': 'prev-run', 'status': 'succeeded', 'stale': False,
        })
        prev_suggestion = self.env['stock.reorder.suggestion'].create({
            'run_id': prev_run.id,
            'orderpoint_id': self.orderpoint.id,
            'product_id': self.product.id,
            'suggested_min_qty': 3.0,
            'suggested_max_qty': 9.0,
        })
        self.orderpoint.advisor_suggestion_id = prev_suggestion.id

        with patch.dict(os.environ, {
            'REORDER_ADVISOR_ENDPOINT_URL': 'https://advisor.example',
            'REORDER_ADVISOR_API_TOKEN': 'sekret',
        }), patch.object(ReorderAdvisorClient, 'request_run', side_effect=ReorderAdvisorError('boom')):
            run = Orderpoint._request_advisor_run()

        self.assertEqual(run.status, 'failed')
        self.assertTrue(prev_run.stale)
        self.assertTrue(self.orderpoint.advisor_stale)

    def test_no_endpoint_falls_back_to_local(self):
        Orderpoint = self.env['stock.warehouse.orderpoint']
        with patch.dict(os.environ, {}, clear=True):
            run = Orderpoint._request_advisor_run()
        # No run record is created; the local fallback returns an empty recordset.
        self.assertFalse(run)
        self.assertEqual(
            self.env['stock.reorder.advisor.run'].search_count([]), 0,
        )

    # -- guarded apply -----------------------------------------------------
    def test_apply_prefers_fresh_advisor_suggestion(self):
        run = self.env['stock.reorder.advisor.run'].create({
            'run_id': 'r-apply', 'status': 'succeeded', 'stale': False,
        })
        suggestion = self.env['stock.reorder.suggestion'].create({
            'run_id': run.id,
            'orderpoint_id': self.orderpoint.id,
            'product_id': self.product.id,
            'suggested_min_qty': 3.5,
            'suggested_max_qty': 10.0,
        })
        self.orderpoint.advisor_suggestion_id = suggestion.id

        self.orderpoint.action_apply_suggested_min_max()
        self.assertEqual(self.orderpoint.product_min_qty, 3.5)
        self.assertEqual(self.orderpoint.product_max_qty, 10.0)

    def test_apply_ignores_stale_advisor_suggestion(self):
        run = self.env['stock.reorder.advisor.run'].create({
            'run_id': 'r-stale', 'status': 'succeeded', 'stale': True,
        })
        suggestion = self.env['stock.reorder.suggestion'].create({
            'run_id': run.id,
            'orderpoint_id': self.orderpoint.id,
            'product_id': self.product.id,
            'suggested_min_qty': 3.5,
            'suggested_max_qty': 10.0,
        })
        self.orderpoint.advisor_suggestion_id = suggestion.id

        # A stale suggestion must not be applied; the action falls back to the
        # local inline suggestion (0.0 for a no-demand product), not 3.5/10.0.
        self.orderpoint.action_apply_suggested_min_max()
        self.assertNotEqual(self.orderpoint.product_min_qty, 3.5)
        self.assertNotEqual(self.orderpoint.product_max_qty, 10.0)
        self.assertEqual(self.orderpoint.product_min_qty, self.orderpoint.suggested_min_qty)
        self.assertEqual(self.orderpoint.product_max_qty, self.orderpoint.suggested_max_qty)
