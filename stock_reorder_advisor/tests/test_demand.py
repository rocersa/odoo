# -*- coding: utf-8 -*-

from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestDemandStatistics(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env['product.product'].create({
            'name': 'Advisor Demand Test Product',
            'type': 'consu',
            'is_storable': True,
        })

    def _stats(self, events, analysis_days=365):
        with patch.object(type(self.product), '_get_demand_history', return_value=events):
            return self.product._compute_demand_statistics([], analysis_days=analysis_days)

    def test_single_sale_is_not_multiplied_by_365(self):
        now = fields.Datetime.now()
        stats = self._stats([{'date': now, 'qty': 45.0, 'origin': 'SO001'}])
        self.assertEqual(stats['order_count'], 1)
        self.assertAlmostEqual(stats['avg_order_size'], 45.0)
        self.assertAlmostEqual(stats['annualised_demand'], 45.0)
        self.assertAlmostEqual(stats['avg_order_interval_days'], 365.0)

    def test_annualisation_uses_configured_window(self):
        now = fields.Datetime.now()
        events = [
            {'date': now - timedelta(days=10), 'qty': 10.0, 'origin': 'SO001'},
            {'date': now, 'qty': 20.0, 'origin': 'SO002'},
        ]
        stats = self._stats(events, analysis_days=365)
        self.assertAlmostEqual(stats['annualised_demand'], 30.0)
        self.assertAlmostEqual(stats['avg_order_interval_days'], 182.5)
        stats = self._stats(events, analysis_days=73)
        self.assertAlmostEqual(stats['annualised_demand'], 30.0 * 365.0 / 73.0)
        self.assertAlmostEqual(stats['avg_order_interval_days'], 36.5)

    def test_no_events_returns_zero_demand(self):
        stats = self._stats([])
        self.assertEqual(stats['order_count'], 0)
        self.assertEqual(stats['annualised_demand'], 0.0)
        self.assertFalse(stats['last_sale_date'])

    def test_lead_time_std_uses_window_rate(self):
        Orderpoint = self.env['stock.warehouse.orderpoint']
        stats = {
            'order_count': 2,
            'avg_order_size': 10.0,
            'std_order_size': 5.0,
        }
        expected = ((2 * 90.0 / 365.0) * (5.0 ** 2 + 10.0 ** 2)) ** 0.5
        self.assertAlmostEqual(Orderpoint._get_lead_time_demand_std(stats, 90.0, 365), expected)

    def test_lead_time_std_needs_two_events(self):
        Orderpoint = self.env['stock.warehouse.orderpoint']
        one_event = {
            'order_count': 1,
            'avg_order_size': 45.0,
            'std_order_size': 0.0,
        }
        two_events = {
            'order_count': 2,
            'avg_order_size': 10.0,
            'std_order_size': 5.0,
        }
        self.assertEqual(Orderpoint._get_lead_time_demand_std(one_event, 90.0, 365), 0.0)
        self.assertEqual(Orderpoint._get_lead_time_demand_std(two_events, 0.0, 365), 0.0)
