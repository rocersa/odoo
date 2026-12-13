# -*- coding: utf-8 -*-

from odoo import api, fields, models


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    hide_in_overview = fields.Boolean(
        string="Hide from Overview",
        compute="_compute_hide_in_overview",
        store=True,
        help="Hide this operation from the Inventory overview. It is an internal "
             "manufacturing step (or the Corten manufacturing type); staff should "
             "not run it directly, but it stays available for debugging.",
    )

    @api.depends("code", "warehouse_id")
    def _compute_hide_in_overview(self):
        Warehouse = self.env["stock.warehouse"].sudo()
        gabion = Warehouse.search([("company_id.name", "=like", "Gabion%")])
        corten = Warehouse.search([
            "|",
            ("company_id.name", "ilike", "corten"),
            ("company_id.name", "ilike", "cor-ten"),
        ])
        hidden = (
            gabion.pbm_type_id
            | gabion.manu_type_id
            | gabion.sam_type_id
            | corten.manu_type_id
        ).ids
        for picking_type in self:
            picking_type.hide_in_overview = picking_type.id in hidden
