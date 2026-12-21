# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

import json
import math
import os
import time
from collections import defaultdict
from datetime import datetime
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.tools import float_compare, float_is_zero, float_round

from .reorder_advisor_client import ReorderAdvisorClient, ReorderAdvisorError


class StockWarehouseOrderpoint(models.Model):
    _inherit = 'stock.warehouse.orderpoint'

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------
    analysis_days = fields.Integer(
        string='Analysis Period (days)',
        default=lambda self: self.env.company.reorder_analysis_days,
        help='Historical window used to compute demand statistics.',
    )
    service_level_pct = fields.Float(
        string='Target Service Level (%)',
        default=lambda self: self.env.company.reorder_default_service_level,
        help='Target probability of not stocking out during lead time.',
    )

    # ------------------------------------------------------------------
    # Demand pattern & statistics
    # ------------------------------------------------------------------
    demand_pattern = fields.Selection([
        ('none', 'No Demand'),
        ('smooth', 'Smooth'),
        ('erratic', 'Erratic'),
        ('intermittent', 'Intermittent'),
        ('lumpy', 'Lumpy'),
    ], string='Demand Pattern', compute='_compute_demand_stats', store=True)

    annual_demand_units = fields.Float(
        string='Annual Demand (units)', compute='_compute_demand_stats', store=True)
    avg_order_size = fields.Float(
        string='Avg Order Size', compute='_compute_demand_stats', store=True)
    max_order_size = fields.Float(
        string='Max Order Size', compute='_compute_demand_stats', store=True)
    avg_order_interval_days = fields.Float(
        string='Avg Order Interval (days)', compute='_compute_demand_stats', store=True)
    std_order_size = fields.Float(
        string='Order Size Std Dev', compute='_compute_demand_stats', store=True)
    std_order_interval_days = fields.Float(
        string='Order Interval Std Dev', compute='_compute_demand_stats', store=True)
    last_sale_date = fields.Date(
        string='Last Sale Date', compute='_compute_demand_stats', store=True)

    # ------------------------------------------------------------------
    # Lead-time risk
    # ------------------------------------------------------------------
    lead_time_demand = fields.Float(
        string='Lead-Time Demand', compute='_compute_demand_stats', store=True)
    lead_time_demand_std = fields.Float(
        string='Lead-Time Demand Std Dev', compute='_compute_demand_stats', store=True)

    # ------------------------------------------------------------------
    # Suggestions
    # ------------------------------------------------------------------
    suggested_safety_stock = fields.Float(
        string='Suggested Safety Stock', compute='_compute_suggestions', store=True)
    suggested_min_qty = fields.Float(
        string='Suggested Min Qty', compute='_compute_suggestions', store=True)
    suggested_max_qty = fields.Float(
        string='Suggested Max Qty', compute='_compute_suggestions', store=True)
    suggested_order_qty = fields.Float(
        string='Suggested Order Qty', compute='_compute_suggestions', store=True)
    coverage_days = fields.Float(
        string='Coverage (days)', compute='_compute_suggestions', store=True,
        help='Estimated days of stock on hand at current demand rate.')
    stockout_risk_score = fields.Selection([
        ('low', 'Low'),
        ('medium', 'Medium'),
        ('high', 'High'),
        ('critical', 'Critical'),
    ], string='Stockout Risk', compute='_compute_suggestions', store=True)

    # ------------------------------------------------------------------
    # Advisor message
    # ------------------------------------------------------------------
    advisor_message = fields.Html(
        string='Advisor Notes', compute='_compute_advisor_message', store=True,
        sanitize=True)

    # ------------------------------------------------------------------
    # Server-calculated advisor suggestion (advisory only)
    # ------------------------------------------------------------------
    # The server-calculated suggestion is stored on stock.reorder.suggestion and
    # surfaced here via a plain pointer. No compute method and no record read
    # ever makes a network call: the job path populates this and the UI reads it.
    advisor_suggestion_id = fields.Many2one(
        'stock.reorder.suggestion', string='Advisor Suggestion', index=True,
        copy=False,
    )
    advisor_stale = fields.Boolean(
        related='advisor_suggestion_id.run_id.stale', string='Advisor Stale',
        help='The last-good suggestion shown is out of date because a refresh failed.',
    )
    advisor_model_version = fields.Char(
        related='advisor_suggestion_id.run_id.model_version', string='Model Version',
    )
    advisor_confidence = fields.Float(
        related='advisor_suggestion_id.confidence', string='Advisor Confidence',
    )
    advisor_demand_pattern = fields.Selection([
        ('none', 'No Demand'),
        ('smooth', 'Smooth'),
        ('erratic', 'Erratic'),
        ('intermittent', 'Intermittent'),
        ('lumpy', 'Lumpy'),
    ], related='advisor_suggestion_id.demand_pattern', string='Advisor Pattern')
    advisor_safety_stock = fields.Float(
        related='advisor_suggestion_id.safety_stock', string='Advisor Safety Stock',
    )
    advisor_lead_time_demand = fields.Float(
        related='advisor_suggestion_id.lead_time_demand', string='Advisor Lead-Time Demand',
    )
    advisor_suggested_min_qty = fields.Float(
        related='advisor_suggestion_id.suggested_min_qty', string='Advisor Min Qty',
    )
    advisor_suggested_max_qty = fields.Float(
        related='advisor_suggestion_id.suggested_max_qty', string='Advisor Max Qty',
    )
    advisor_suggested_order_qty = fields.Float(
        related='advisor_suggestion_id.suggested_order_qty', string='Advisor Order Qty',
    )
    advisor_evidence = fields.Text(
        related='advisor_suggestion_id.evidence_text', string='Advisor Evidence',
    )

    # ------------------------------------------------------------------
    # Computations
    # ------------------------------------------------------------------
    @api.depends('product_id', 'location_id', 'analysis_days',
                 'product_id.stock_move_ids.state',
                 'product_id.stock_move_ids.date')
    def _compute_demand_stats(self):
        for orderpoint in self:
            if not orderpoint.product_id or not orderpoint.location_id:
                orderpoint._set_no_demand()
                continue

            wh_location_ids = orderpoint.env['stock.location'].search([
                ('id', 'child_of', orderpoint.warehouse_id.view_location_id.id)
            ]).ids
            stats = orderpoint.product_id._compute_demand_statistics(
                wh_location_ids, orderpoint.analysis_days)

            orderpoint.annual_demand_units = stats['annualised_demand']
            orderpoint.avg_order_size = stats['avg_order_size']
            orderpoint.max_order_size = stats['max_order_size']
            orderpoint.avg_order_interval_days = stats['avg_order_interval_days']
            orderpoint.std_order_size = stats['std_order_size']
            orderpoint.std_order_interval_days = stats['std_interval_days']
            orderpoint.last_sale_date = stats['last_sale_date']

            orderpoint.demand_pattern = orderpoint._classify_demand_pattern(
                stats['order_count'],
                stats['avg_order_interval_days'],
                stats['std_order_size'],
                stats['avg_order_size'],
            )

            # Lead-time demand
            lead_days = orderpoint.lead_days or 0.0
            daily_rate = (stats['annualised_demand'] / 365.0)
            orderpoint.lead_time_demand = daily_rate * lead_days
            orderpoint.lead_time_demand_std = orderpoint._get_lead_time_demand_std(
                stats, lead_days, orderpoint.analysis_days)

    @api.model
    def _get_lead_time_demand_std(self, stats, lead_days, analysis_days):
        """Lead-time demand uncertainty from the same window as the demand rate.

        Demand events are modelled as a compound Poisson process: expected
        orders in lead time come from the event count over the analysis window,
        with event size variance from the sample. A single event has no
        dispersion evidence, so its safety-stock input stays zero.
        """
        if stats['order_count'] < 2 or lead_days <= 0:
            return 0.0
        expected_orders_in_lead_time = (
            stats['order_count'] * lead_days / max(analysis_days, 1)
        )
        variance = expected_orders_in_lead_time * (
            stats['std_order_size'] ** 2 + stats['avg_order_size'] ** 2
        )
        return math.sqrt(variance)

    @api.depends('lead_time_demand', 'lead_time_demand_std', 'service_level_pct',
                 'avg_order_size', 'annual_demand_units', 'demand_pattern',
                 'qty_on_hand')
    def _compute_suggestions(self):
        for orderpoint in self:
            rounding = orderpoint.product_uom.rounding
            service_level = max(0.0, min(100.0, orderpoint.service_level_pct or 95.0))
            z = self._service_level_to_z(service_level)

            safety = z * orderpoint.lead_time_demand_std
            suggested_min = orderpoint.lead_time_demand + safety

            # Slow movers: max should cover lead time + a review period.
            review_days = 30.0 if orderpoint.annual_demand_units < orderpoint.env.company.reorder_slow_mover_threshold else 14.0
            daily_rate = orderpoint.annual_demand_units / 365.0
            suggested_max = suggested_min + max(orderpoint.avg_order_size, daily_rate * review_days)

            orderpoint.suggested_safety_stock = float_round(safety, precision_rounding=rounding)
            orderpoint.suggested_min_qty = float_round(suggested_min, precision_rounding=rounding)
            orderpoint.suggested_max_qty = float_round(suggested_max, precision_rounding=rounding)
            orderpoint.suggested_order_qty = float_round(
                max(0.0, suggested_max - orderpoint.qty_forecast),
                precision_rounding=rounding,
            )

            # Coverage days based on annual demand
            if daily_rate > 0:
                orderpoint.coverage_days = orderpoint.qty_on_hand / daily_rate
            else:
                orderpoint.coverage_days = 9999.0

            orderpoint.stockout_risk_score = orderpoint._evaluate_stockout_risk()

    @api.depends('demand_pattern', 'stockout_risk_score', 'suggested_min_qty',
                 'suggested_max_qty', 'product_min_qty', 'product_max_qty',
                 'coverage_days', 'avg_order_size')
    def _compute_advisor_message(self):
        for orderpoint in self:
            messages = []
            pattern = orderpoint.demand_pattern

            if pattern == 'none':
                messages.append(_(
                    'No historical demand found in the analysis period. '
                    'Consider setting a manual Min/Max or reviewing whether '
                    'this product should remain stocked.'
                ))
            elif pattern == 'intermittent':
                messages.append(_(
                    'Intermittent demand: average gap between orders is '
                    '%(interval).0f days. A periodic review (e.g. monthly) '
                    'often works better than reacting to every sale.',
                    interval=orderpoint.avg_order_interval_days,
                ))
            elif pattern == 'lumpy':
                messages.append(_(
                    'Lumpy demand: order sizes vary widely. Ensure Min Qty can '
                    'absorb at least one large order (max historical size: '
                    '%(max_size).0f).',
                    max_size=orderpoint.max_order_size,
                ))
            elif pattern == 'erratic':
                messages.append(_(
                    'Erratic demand: both timing and quantity are variable. '
                    'Safety stock should be set conservatively.'
                ))

            if orderpoint.stockout_risk_score in ('high', 'critical'):
                messages.append(_(
                    'High stockout risk: current Min Qty (%(current_min).0f) is '
                    'below the suggested Min Qty (%(suggested_min).0f).',
                    current_min=orderpoint.product_min_qty,
                    suggested_min=orderpoint.suggested_min_qty,
                ))

            if orderpoint.coverage_days > 365:
                messages.append(_(
                    'More than one year of supply on hand. Consider reducing '
                    'Max Qty to free up capital and shelf space.'
                ))
            elif orderpoint.coverage_days < orderpoint.lead_days and orderpoint.demand_pattern != 'none':
                messages.append(_(
                    'Coverage (%(coverage).0f days) is less than supplier lead '
                    'time (%(lead).0f days). A replenishment should already be '
                    'in flight.',
                    coverage=orderpoint.coverage_days,
                    lead=orderpoint.lead_days,
                ))

            orderpoint.advisor_message = '<br/>'.join(messages) if messages else False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _set_no_demand(self):
        self.update({
            'demand_pattern': 'none',
            'annual_demand_units': 0.0,
            'avg_order_size': 0.0,
            'max_order_size': 0.0,
            'avg_order_interval_days': 0.0,
            'std_order_size': 0.0,
            'std_order_interval_days': 0.0,
            'last_sale_date': False,
            'lead_time_demand': 0.0,
            'lead_time_demand_std': 0.0,
        })

    def _classify_demand_pattern(self, order_count, avg_interval, std_size, avg_size):
        if order_count == 0:
            return 'none'
        if avg_size == 0:
            return 'none'
        cv_size = std_size / avg_size if avg_size else 0.0
        # Thresholds are rules of thumb from spare-parts inventory literature.
        is_intermittent = avg_interval > 30.0
        is_erratic = cv_size > 1.0
        if is_intermittent and is_erratic:
            return 'lumpy'
        if is_intermittent:
            return 'intermittent'
        if is_erratic:
            return 'erratic'
        return 'smooth'

    def _evaluate_stockout_risk(self):
        rounding = self.product_uom.rounding
        if self.demand_pattern == 'none':
            return 'low'
        if float_compare(self.product_min_qty, self.suggested_min_qty, precision_rounding=rounding) < 0:
            if self.coverage_days < self.lead_days:
                return 'critical'
            return 'high'
        if float_compare(self.product_max_qty, self.suggested_max_qty, precision_rounding=rounding) < 0:
            return 'medium'
        return 'low'

    @api.model
    def _service_level_to_z(self, service_level_pct):
        """Return the Z-score for a one-sided service level.

        Uses a coarse lookup table. Replace with a proper inverse normal CDF
        if higher precision is required.
        """
        table = {
            50.0: 0.00,
            60.0: 0.25,
            70.0: 0.52,
            75.0: 0.67,
            80.0: 0.84,
            85.0: 1.04,
            90.0: 1.28,
            95.0: 1.65,
            97.0: 1.88,
            98.0: 2.05,
            99.0: 2.33,
            99.5: 2.58,
            99.9: 3.09,
        }
        if service_level_pct in table:
            return table[service_level_pct]
        # Linear interpolation between nearest table entries.
        levels = sorted(table.keys())
        for i in range(1, len(levels)):
            if levels[i - 1] <= service_level_pct <= levels[i]:
                low_z, high_z = table[levels[i - 1]], table[levels[i]]
                ratio = (service_level_pct - levels[i - 1]) / (levels[i] - levels[i - 1])
                return low_z + (high_z - low_z) * ratio
        return table[95.0]

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_apply_suggested_min_max(self):
        """Guarded human apply. Prefers the server-calculated suggestion when a
        fresh one exists, else falls back to the local inline suggestion. This
        is the only write path — nothing applies min/max unattended."""
        for orderpoint in self:
            if orderpoint.advisor_suggestion_id and not orderpoint.advisor_stale:
                orderpoint.product_min_qty = orderpoint.advisor_suggested_min_qty
                orderpoint.product_max_qty = orderpoint.advisor_suggested_max_qty
            else:
                orderpoint.product_min_qty = orderpoint.suggested_min_qty
                orderpoint.product_max_qty = orderpoint.suggested_max_qty
        return True

    def action_recompute_advisor(self):
        """Manual local inline recompute (no network)."""
        self._compute_demand_stats()
        self._compute_suggestions()
        self._compute_advisor_message()
        return True

    def action_request_advisor_run(self):
        """UI action: rebuild the demand table and request a server run."""
        self._request_advisor_run()
        return True

    # ------------------------------------------------------------------
    # Endpoint job orchestration
    # ------------------------------------------------------------------
    @api.model
    def _get_advisor_client(self):
        """Return (client, base_url, token) or (None, None, None). The endpoint
        URL and token come from the Odoo.sh environment — never the repo, the
        database, or a plainly visible config value."""
        base_url = os.environ.get('REORDER_ADVISOR_ENDPOINT_URL', '').strip()
        token = os.environ.get('REORDER_ADVISOR_API_TOKEN', '')
        if not base_url:
            return None, None, None
        return ReorderAdvisorClient(base_url, token), base_url, token

    @api.model
    def _build_demand_events(self, company=None):
        """Build the canonical local demand table for the company (idempotent)."""
        company = company or self.env.company
        country_code = company._get_reorder_country_code()
        analysis_days = company.reorder_analysis_days or 365
        orderpoints = self.search([
            ('company_id', '=', company.id),
            ('product_id.is_storable', '=', True),
        ])
        products = orderpoints.mapped('product_id')
        if not products:
            return self.env['stock.reorder.demand.event']
        location_ids = orderpoints.mapped('warehouse_id.view_location_id').ids
        return self.env['stock.reorder.demand.event']._build_from_history(
            company, products, location_ids, analysis_days, country_code,
        )

    @api.model
    def _build_advisor_snapshot(self, company, run_id):
        """Assemble the Corten AU snapshot payload the endpoint consumes. Stock
        is AU on-hand; demand events are the pre-built local table."""
        company = company or self.env.company
        country_code = company._get_reorder_country_code()
        orderpoints = self.search([
            ('company_id', '=', company.id),
            ('product_id.is_storable', '=', True),
        ])
        orderpoint_payload, stock = [], []
        for orderpoint in orderpoints:
            sku = orderpoint.product_id.default_code or ('P%s' % orderpoint.product_id.id)
            orderpoint_payload.append({
                'id': orderpoint.id,
                'productKey': sku,
                'productId': orderpoint.product_id.id,
                'leadDays': orderpoint.lead_days or 0.0,
                'minQty': orderpoint.product_min_qty or 0.0,
                'maxQty': orderpoint.product_max_qty or 0.0,
                'qtyForecast': orderpoint.qty_forecast or 0.0,
                'serviceLevelPct': orderpoint.service_level_pct or company.reorder_default_service_level,
            })
            stock.append({'productKey': sku, 'onHand': orderpoint.qty_on_hand or 0.0})

        events = self.env['stock.reorder.demand.event'].search([
            ('company_id', '=', company.id),
        ])
        demand_events = [{
            'productKey': event.product_id.default_code or ('P%s' % event.product_id.id),
            'country': event.country_code,
            'date': fields.Date.to_string(event.event_date),
            'qty': event.quantity,
        } for event in events]

        return {
            'runId': run_id,
            'source': 'odoo',
            'country': country_code,
            'analysisDays': company.reorder_analysis_days or 365,
            'generatedAt': fields.Datetime.to_string(fields.Datetime.now()),
            'orderpoints': orderpoint_payload,
            'stock': stock,
            'demandEvents': demand_events,
        }

    @api.model
    def _ingest_suggestions(self, run, result):
        """Store the server's suggestions keyed to run/orderpoint/product and
        point each orderpoint at its fresh suggestion."""
        Suggestion = self.env['stock.reorder.suggestion']
        Orderpoint = self.env['stock.warehouse.orderpoint']
        for item in result.get('suggestions') or []:
            orderpoint_id = int(item.get('orderpointId'))
            orderpoint = Orderpoint.browse(orderpoint_id).exists()
            if not orderpoint:
                continue
            evidence = item.get('evidence') or {}
            suggestion = Suggestion.create({
                'run_id': run.id,
                'orderpoint_id': orderpoint.id,
                'product_id': orderpoint.product_id.id,
                'demand_pattern': item.get('demandPattern'),
                'annual_demand_units': evidence.get('annualDemand'),
                'lead_time_demand': item.get('leadTimeDemand'),
                'lead_time_demand_std': item.get('leadTimeDemandStd'),
                'safety_stock': item.get('safetyStock'),
                'suggested_min_qty': item.get('suggestedMin'),
                'suggested_max_qty': item.get('suggestedMax'),
                'suggested_order_qty': item.get('suggestedOrderQty'),
                'confidence': item.get('confidence'),
                'evidence_text': json.dumps(evidence),
            })
            orderpoint.advisor_suggestion_id = suggestion.id
        return True

    @api.model
    def _mark_current_stale(self, company):
        """Flag the previously successful runs for the company as stale (their
        suggestions are last-good but out of date)."""
        self.env['stock.reorder.advisor.run'].search([
            ('company_id', '=', company.id),
            ('status', '=', 'succeeded'),
            ('stale', '=', False),
        ]).write({'stale': True})

    @api.model
    def _request_advisor_run(self):
        """Request a run from the endpoint and ingest the suggestions. Falls
        back to a local recompute when the endpoint is not configured. Never
        blocks orderpoint edits and never writes blanks: on failure the previous
        results are kept and marked stale."""
        client, base_url, _token = self._get_advisor_client()
        if not client:
            return self._local_recompute_advisor()

        company = self.env.company
        self._build_demand_events(company)
        Run = self.env['stock.reorder.advisor.run']
        run_id = ReorderAdvisorClient.new_run_id()
        run = Run.create({
            'run_id': run_id,
            'source': 'server',
            'status': 'requested',
            'company_id': company.id,
            'endpoint_url': base_url,
        })

        try:
            snapshot = self._build_advisor_snapshot(company, run_id)
            response = client.request_run(snapshot)
            run.status = 'running'
            run.started_at = fields.Datetime.now()

            # The endpoint may defer heavy work: poll (bounded) for the result.
            result = client.get_run(run_id)
            for _attempt in range(5):
                if result.get('status') in ('succeeded', 'failed'):
                    break
                time.sleep(2.0)
                result = client.get_run(run_id)

            if result.get('status') != 'succeeded':
                raise ReorderAdvisorError(
                    'run did not succeed: %s' % (result.get('error') or result.get('status'))
                )

            self._ingest_suggestions(run, result)
            run.write({
                'status': 'succeeded',
                'model_version': result.get('modelVersion'),
                'finished_at': fields.Datetime.now(),
                'stale': False,
            })
        except ReorderAdvisorError as exc:
            self._mark_current_stale(company)
            run.write({
                'status': 'failed',
                'error_message': str(exc),
                'finished_at': fields.Datetime.now(),
                'stale': True,
            })
        except Exception as exc:  # pylint: disable=broad-except
            self._mark_current_stale(company)
            run.write({
                'status': 'failed',
                'error_message': 'unexpected error: %s' % exc,
                'finished_at': fields.Datetime.now(),
                'stale': True,
            })
        return run

    @api.model
    def _local_recompute_advisor(self):
        """Fallback when the endpoint is not configured: recompute the local
        inline statistics (no network)."""
        orderpoints = self.search([('product_id.is_storable', '=', True)])
        orderpoints.action_recompute_advisor()
        return self.env['stock.reorder.advisor.run']

    @api.model
    def cron_recompute_advisor(self):
        """Nightly: request a server run (falls back to local recompute)."""
        self._request_advisor_run()
