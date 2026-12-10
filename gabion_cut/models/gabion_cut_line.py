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
    pattern = fields.Char(
        string="Cut",
        compute="_compute_pattern",
        help="The cut in shop-floor terms: sources × source → outputs × part + offcuts.",
    )

    @api.depends(
        "source_id.default_code", "source_id.display_name", "source_qty",
        "pieces_per_source", "picking_id.name",
        "output_id.default_code", "output_id.display_name", "output_qty",
        "offcut_id.default_code", "offcut_id.display_name", "offcut_qty",
    )
    def _compute_pattern(self):
        for line in self:
            source = line.source_id.default_code or line.source_id.display_name or "?"
            output = line.output_id.default_code or line.output_id.display_name or "?"
            destination = line.picking_id.name or "Stock"
            text = "%g × %s → %g × %s → %s" % (
                line.source_qty, source, line.output_qty, output, destination
            )
            if line.offcut_id:
                offcut = line.offcut_id.default_code or line.offcut_id.display_name or "?"
                text += " + %g × %s → Stock" % (line.offcut_qty, offcut)
            if line.pieces_per_source > 1:
                text += " (%d-up)" % line.pieces_per_source
            line.pattern = text
