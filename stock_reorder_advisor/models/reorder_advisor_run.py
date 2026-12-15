# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class StockReorderAdvisorRun(models.Model):
    """One calculation run against the reorder-advisor endpoint.

    Stores run metadata — idempotency key, source, model version, status, stale
    flag and timestamps — so a suggestion is traceable to its inputs and run.
    A failed run leaves last-good results in place and marks them stale.
    """

    _name = 'stock.reorder.advisor.run'
    _description = 'Reorder Advisor Run'
    _order = 'id desc'

    run_id = fields.Char(string='Run ID', required=True, index=True)
    source = fields.Selection([
        ('odoo', 'Odoo'),
        ('server', 'Server'),
    ], string='Source', default='server')
    model_version = fields.Char(string='Model Version')
    status = fields.Selection([
        ('requested', 'Requested'),
        ('running', 'Running'),
        ('succeeded', 'Succeeded'),
        ('failed', 'Failed'),
    ], string='Status', default='requested', index=True)
    stale = fields.Boolean(
        string='Stale', default=False,
        help='A later run failed, so these results are last-good but out of date.',
    )
    company_id = fields.Many2one(
        'res.company', string='Company', index=True,
        default=lambda self: self.env.company,
    )
    endpoint_url = fields.Char(string='Endpoint URL')
    requested_at = fields.Datetime(string='Requested At', default=fields.Datetime.now)
    started_at = fields.Datetime(string='Started At')
    finished_at = fields.Datetime(string='Finished At')
    error_message = fields.Text(string='Error')

    suggestion_ids = fields.One2many(
        'stock.reorder.suggestion', 'run_id', string='Suggestions',
    )

    _sql_constraints = [
        ('advisor_run_unique', 'unique(run_id, company_id)',
         'A run with this id already exists for the company.'),
    ]
