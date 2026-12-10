# -*- coding: utf-8 -*-

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    gabion_cut_enabled = fields.Boolean(
        string="Gabion Cut Plan",
        default=False,
        help="Enable the Gabion cut-plan tools (Manufacture Possible, cut MOs) "
             "for this company. Keep it off on the Corten companies.",
    )
