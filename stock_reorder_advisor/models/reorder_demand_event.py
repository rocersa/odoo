# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models


class StockReorderDemandEvent(models.Model):
    """Canonical local demand/staging table.

    One row per (product, company, country, date) with the summed quantity of
    done outgoing demand. Built once from Odoo moves by
    ``stock.warehouse.orderpoint._build_demand_events`` and read by the advisor
    snapshot, so the snapshot does not re-scan moves per orderpoint.
    """

    _name = 'stock.reorder.demand.event'
    _description = 'Stock Reorder Demand Event'
    _order = 'event_date desc, id desc'

    product_id = fields.Many2one(
        'product.product', string='Product', required=True,
        ondelete='cascade', index=True,
    )
    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True,
        default=lambda self: self.env.company,
    )
    country_code = fields.Char(string='Country', required=True, index=True)
    event_date = fields.Date(string='Event Date', required=True, index=True)
    quantity = fields.Float(string='Quantity', required=True)
    origin = fields.Char(string='Origin')

    @api.model
    def _build_from_history(self, company, products, location_ids, analysis_days, country_code):
        """Rebuild this company's demand events from the supplied products'
        demand history. Idempotent: wipes the company's rows first, then creates
        one aggregated row per (product, date)."""
        self.search([('company_id', '=', company.id)]).unlink()
        aggregated = {}
        for product in products:
            for event in product._get_demand_history(location_ids, analysis_days):
                key = (product.id, event['date'].date())
                aggregated[key] = aggregated.get(key, 0.0) + event['qty']
        if not aggregated:
            return self
        rows = [{
            'product_id': pid,
            'company_id': company.id,
            'country_code': country_code,
            'event_date': date,
            'quantity': qty,
        } for (pid, date), qty in aggregated.items()]
        return self.create(rows)
