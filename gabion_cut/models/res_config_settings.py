# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    gabion_cut_enabled = fields.Boolean(
        string="Gabion Cut Plan",
        related="company_id.gabion_cut_enabled",
        readonly=False,
        help="Enable the Gabion cut-plan tools for this company.",
    )
