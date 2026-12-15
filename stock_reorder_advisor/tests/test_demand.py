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

    def test_annualisation_uses_configured_window(self):
        now = fields.Datetime.now()
        events = [
            {'date': now - timedelta(days=10), 'qty': 10.0, 'origin': 'SO001'},
            {'date': now, 'qty': 20.0, 'origin': 'SO002'},
        ]
        stats = self._stats(events, analysis_days=365)
        self.assertAlmostEqual(stats['annualised_demand'], 30.0)
        stats = self._stats(events, analysis_days=73)
        self.assertAlmostEqual(stats['annualised_demand'], 30.0 * 365.0 / 73.0)

    def test_no_events_returns_zero_demand(self):
        stats = self._stats([])
        self.assertEqual(stats['order_count'], 0)
        self.assertEqual(stats['annualised_demand'], 0.0)
        self.assertFalse(stats['last_sale_date'])
