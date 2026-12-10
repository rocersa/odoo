# -*- coding: utf-8 -*-

from odoo import api, fields, models


class MrpProduction(models.Model):
    _inherit = "mrp.production"

    gabion_plan_ref = fields.Char(
        string="Cut Plan Reference",
        copy=False,
        readonly=True,
        help="The plan line that created this cut MO, e.g. CUT/AUC/PICK/00194.",
    )
    gabion_is_cut = fields.Boolean(
        string="Gabion Cut",
        compute="_compute_gabion_is_cut",
        store=True,
    )
    cut_line_ids = fields.One2many(
        "gabion.cut.line",
        "production_id",
        string="Cut lines",
    )
    gabion_pick_id = fields.Many2one(
        "stock.picking",
        string="Destination pick",
        copy=False,
        readonly=True,
        help="The delivery this cut MO supplies; its offcuts go back to stock.",
    )

    @api.depends("gabion_plan_ref")
    def _compute_gabion_is_cut(self):
        for production in self:
            production.gabion_is_cut = bool(production.gabion_plan_ref)
