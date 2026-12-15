# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class StockReorderSuggestion(models.Model):
    """A single server-calculated suggestion, keyed to a run and an orderpoint.

    Advisory only: nothing here writes min/max automatically. The guarded
    ``action_apply_suggested_min_max`` is the only path that copies a
    suggestion onto the orderpoint rules, and it never runs unattended.
    """

    _name = 'stock.reorder.suggestion'
    _description = 'Reorder Suggestion'
    _order = 'id desc'

    run_id = fields.Many2one(
        'stock.reorder.advisor.run', string='Run', required=True,
        ondelete='cascade', index=True,
    )
    orderpoint_id = fields.Many2one(
        'stock.warehouse.orderpoint', string='Orderpoint', required=True,
        ondelete='cascade', index=True,
    )
    product_id = fields.Many2one(
        'product.product', string='Product', index=True,
    )

    demand_pattern = fields.Selection([
        ('none', 'No Demand'),
        ('smooth', 'Smooth'),
        ('erratic', 'Erratic'),
        ('intermittent', 'Intermittent'),
        ('lumpy', 'Lumpy'),
    ], string='Demand Pattern')

    annual_demand_units = fields.Float(string='Annual Demand (units)')
    lead_time_demand = fields.Float(string='Lead-Time Demand')
    lead_time_demand_std = fields.Float(string='Lead-Time Demand Std Dev')
    safety_stock = fields.Float(string='Safety Stock')
    suggested_min_qty = fields.Float(string='Suggested Min Qty')
    suggested_max_qty = fields.Float(string='Suggested Max Qty')
    suggested_order_qty = fields.Float(string='Suggested Order Qty')
    confidence = fields.Float(string='Confidence')
    evidence_text = fields.Text(
        string='Evidence',
        help='JSON of the model inputs (AU actuals, pooled demand, shrinkage '
             'weight, contributors) so a planner can judge the suggestion.',
    )
