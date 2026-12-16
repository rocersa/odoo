# -*- coding: utf-8 -*-

from odoo import api, fields, models


class GabionCutLine(models.Model):
    _name = "gabion.cut.line"
    _description = "Gabion Cut Line"
    _order = "production_id, sequence, id"

    production_id = fields.Many2one(
        "mrp.production", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    picking_id = fields.Many2one(
        "stock.picking", string="Output to", readonly=True,
        help="The delivery this cut's output belongs to; the offcut goes to stock.",
    )
    source_id = fields.Many2one("product.product", string="Source panel", readonly=True)
    source_qty = fields.Float(string="Sources", readonly=True)
    pieces_per_source = fields.Integer(string="Parts per source", readonly=True)
    output_id = fields.Many2one("product.product", string="Output panel", readonly=True)
    output_qty = fields.Float(string="Output qty", readonly=True)
    offcut_id = fields.Many2one("product.product", string="Offcut", readonly=True)
    offcut_qty = fields.Float(string="Offcut qty", readonly=True)
    offcut_stock = fields.Char(
        string="Offcut stock at",
        compute="_compute_offcut_stock",
        help="Internal locations that already hold this offcut, so it is put away "
             "consistently. 'Multiple' flags an ambiguous placement.",
    )
    pattern = fields.Char(
        string="Cut",
        compute="_compute_pattern",
        help="The cut in shop-floor terms: sources × source → outputs × part + offcuts.",
    )

    @api.depends(
        "source_id.default_code", "source_id.display_name", "source_qty",
        "pieces_per_source",
        "output_id.default_code", "output_id.display_name", "output_qty",
        "offcut_id.default_code", "offcut_id.display_name", "offcut_qty",
    )
    def _compute_pattern(self):
        for line in self:
            source = line.source_id.default_code or line.source_id.display_name or "?"
            output = line.output_id.default_code or line.output_id.display_name or "?"
            # The operation is a single pick, so the line names the action, not a
            # pick reference: the output is packed for the order, the offcut is
            # stored back on the rack.
            text = "%g × %s → %g × %s (Pack)" % (
                line.source_qty, source, line.output_qty, output
            )
            if line.offcut_id:
                offcut = line.offcut_id.default_code or line.offcut_id.display_name or "?"
                text += " + %g × %s (Store)" % (line.offcut_qty, offcut)
            line.pattern = text

    @api.depends("offcut_id", "picking_id", "production_id")
    def _compute_offcut_stock(self):
        Quant = self.env["stock.quant"].sudo()
        for line in self:
            if not line.offcut_id:
                line.offcut_stock = ""
                continue
            warehouse = (
                line.picking_id.picking_type_id.warehouse_id
                or line.production_id.picking_type_id.warehouse_id
            )
            stock_location = warehouse.lot_stock_id
            if not stock_location:
                line.offcut_stock = "No stock — choose a location"
                continue
            quants = Quant.search([
                ("product_id", "=", line.offcut_id.id),
                ("location_id.usage", "=", "internal"),
                ("location_id", "child_of", stock_location.id),
                ("quantity", ">", 0),
            ])
            totals = {}
            for quant in quants:
                key = quant.location_id.id
                name, qty = totals.get(key, (quant.location_id.complete_name, 0.0))
                totals[key] = (name, qty + quant.quantity)
            if not totals:
                line.offcut_stock = "No stock — choose a location"
                continue
            parts = ["%s (%g)" % (name, qty) for name, qty in totals.values()]
            if len(parts) > 1:
                line.offcut_stock = "Multiple — " + "; ".join(parts)
            else:
                line.offcut_stock = parts[0]
