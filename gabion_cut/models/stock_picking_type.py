# -*- coding: utf-8 -*-

from odoo import api, fields, models


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    gabion_hide_overview = fields.Boolean(
        string="Hide from Overview",
        compute="_compute_gabion_hide_overview",
        store=True,
        help="Hide this operation from the Inventory overview. It is an internal "
             "manufacturing step the cut operation runs; staff should not run it "
             "directly, but it stays available for debugging.",
    )

    @api.depends("code", "warehouse_id")
    def _compute_gabion_hide_overview(self):
        # Match the Gabion companies by name like the enable hook, so the flag is
        # right on install even though the company setting is written afterwards.
        warehouses = self.env["stock.warehouse"].sudo().search([
            ("company_id.name", "=like", "Gabion%"),
        ])
        hidden = (
            warehouses.pbm_type_id
            | warehouses.manu_type_id
            | warehouses.sam_type_id
        ).ids
        for picking_type in self:
            picking_type.gabion_hide_overview = picking_type.id in hidden
