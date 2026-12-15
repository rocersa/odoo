# -*- coding: utf-8 -*-

from odoo import SUPERUSER_ID, api

COMPUTED_FIELDS = [
    'demand_pattern',
    'annual_demand_units',
    'avg_order_size',
    'max_order_size',
    'avg_order_interval_days',
    'std_order_size',
    'std_order_interval_days',
    'last_sale_date',
    'lead_time_demand',
    'lead_time_demand_std',
    'suggested_safety_stock',
    'suggested_min_qty',
    'suggested_max_qty',
    'suggested_order_qty',
    'coverage_days',
    'stockout_risk_score',
    'advisor_message',
]


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    orderpoints = env['stock.warehouse.orderpoint'].search([])
    if not orderpoints:
        return
    fields = env['stock.warehouse.orderpoint']._fields
    for field_name in COMPUTED_FIELDS:
        env.add_to_compute(fields[field_name], orderpoints)
