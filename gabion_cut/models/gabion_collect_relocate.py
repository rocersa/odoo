# -*- coding: utf-8 -*-
"""Store a collect order at the location it actually sits in.

A collect order is a ``stock.picking`` from an internal location to
``Customers`` that waits for the customer to pick it up. The stock is already
reserved from that internal location, so moving the order means moving the
reservation, not just writing a note: otherwise the stock says one place and
the panels are in another, and dispatch draws from the wrong location.

The wizard takes the whole order to the chosen internal location. It moves each
move line's reserved quantity at the quant level and repoints the picking, its
moves and its move lines, so dispatch still validates from where the order is.
"""

from odoo import api, fields, models
from odoo.exceptions import UserError


class GabionCollectRelocate(models.TransientModel):
    _name = "gabion.collect.relocate"
    _description = "Store a collect order at a location"

    picking_id = fields.Many2one(
        "stock.picking", required=True, readonly=True, ondelete="cascade"
    )
    company_id = fields.Many2one(related="picking_id.company_id", readonly=True)
    current_location_id = fields.Many2one(
        related="picking_id.location_id", readonly=True
    )
    warehouse_id = fields.Many2one(
        related="picking_id.picking_type_id.warehouse_id", readonly=True
    )
    location_id = fields.Many2one(
        "stock.location",
        string="Store at",
        required=True,
        domain="[('usage', '=', 'internal'), ('warehouse_id', '=', warehouse_id)]",
        help="The internal location the whole order sits in while it waits for "
             "the customer, such as a bay in the output.",
    )

    def action_move(self):
        self.ensure_one()
        self.picking_id._gabion_relocate_collect(self.location_id)
        return {
            "type": "ir.actions.act_window",
            "res_model": "stock.picking",
            "res_id": self.picking_id.id,
            "view_mode": "form",
            "target": "current",
        }
