# -*- coding: utf-8 -*-
"""Store a delivery order at the location it actually sits in.

A delivery order is a ``stock.picking`` from an internal location to
``Customers`` whose stock is reserved and waiting to leave. The reservation is
held at that internal location, so moving the order means moving the
reservation, not just writing a note: otherwise the stock says one place and
the panels are in another, and dispatch draws from the wrong location.

The wizard takes the whole order to the chosen internal location. It moves each
move line's reserved quantity at the quant level and repoints the picking, its
moves and its move lines, so dispatch still validates from where the order is.
"""

from odoo import api, fields, models
from odoo.exceptions import UserError


class GabionDeliveryRelocate(models.TransientModel):
    _name = "gabion.delivery.relocate"
    _description = "Store a delivery order at a location"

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
        domain="[('usage', '=', 'internal'), ('id', 'child_of', current_location_id)]",
        help="A location under the order's current source, such as a bay in the "
             "output. The delivery keeps the source and moves its stock here.",
    )

    def action_move(self):
        self.ensure_one()
        self.picking_id._gabion_store_order_at(self.location_id)
        return {
            "type": "ir.actions.act_window",
            "res_model": "stock.picking",
            "res_id": self.picking_id.id,
            "view_mode": "form",
            "target": "current",
        }
