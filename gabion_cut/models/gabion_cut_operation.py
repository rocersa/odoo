# -*- coding: utf-8 -*-
"""One operation per order: capture the paper notes, then post the whole chain.

The yard worker carries a printed operation sheet, writes the offcut bay and any
count on it, then enters those here and presses Validate. Validate drives the
3-step chain in one transaction: Pick Components -> MO done -> Store (offcuts to
the chosen bays) -> deliver pick, then offers the delivery slip.
"""

from odoo import api, fields, models
from odoo.exceptions import UserError


class GabionCutOperation(models.TransientModel):
    _name = "gabion.cut.operation"
    _description = "Gabion Cut Operation"

    picking_id = fields.Many2one("stock.picking", required=True, readonly=True)
    company_id = fields.Many2one("res.company", related="picking_id.company_id")
    sheet = fields.Text(related="picking_id.gabion_operation_sheet", readonly=True)
    line_ids = fields.One2many(
        "gabion.cut.operation.line", "operation_id", string="Offcuts to store"
    )

    def action_print_operation(self):
        self.ensure_one()
        report = self.env.ref("gabion_cut.action_report_gabion_operation")
        return report.report_action(self.picking_id)

    def action_validate(self):
        self.ensure_one()
        picking = self.picking_id
        warehouse = picking.picking_type_id.warehouse_id
        Production = self.env["mrp.production"].sudo()
        mos = Production.search([
            ("gabion_pick_id", "=", picking.id),
            ("state", "not in", ("done", "cancel")),
        ])

        # 1. Source panels from stock to Pre-Production.
        for mo in mos:
            for pc in self._mo_pickings(mo, warehouse.pbm_type_id):
                self._validate_picking(pc)

        # 2. Manufacture (Pre-Production -> Post-Production).
        for mo in mos:
            self._mark_mo_done(mo)

        # 3. Store, routing each offcut to the bay the worker wrote down.
        bay_by_product = {
            line.product_id.id: line.location_id
            for line in self.line_ids
            if line.location_id
        }
        for mo in mos:
            for sfp in self._mo_pickings(mo, warehouse.sam_type_id):
                for move in sfp.move_ids:
                    bay = bay_by_product.get(move.product_id.id)
                    if bay:
                        move.location_dest_id = bay.id
                self._validate_picking(sfp)

        # 3b. Optional count: the counted total at the bay becomes the quant.
        for line in self.line_ids:
            if line.location_id and line.count:
                self._apply_count(line.product_id, line.location_id, line.count)

        # 4. Deliver: stock -> output.
        self._validate_picking(picking)

        # Offer the delivery slip for the outbound delivery (the next transfer
        # to the customer), not the pick we just validated.
        outbound = self._outbound_for(picking)
        action = self.env.ref("stock.action_report_picking").report_action(
            outbound or picking
        )
        # Close the operation dialog once the slip is generated.
        action["close_on_report_download"] = True
        return action

    @api.model
    def _outbound_for(self, picking):
        if not picking.sale_id:
            return self.env["stock.picking"]
        return self.env["stock.picking"].search([
            ("company_id", "=", picking.company_id.id),
            ("sale_id", "=", picking.sale_id.id),
            ("picking_type_code", "=", "outgoing"),
            ("location_dest_id.usage", "=", "customer"),
            ("state", "not in", ("done", "cancel")),
        ])

    # ------------------------------------------------------------------
    @api.model
    def _mo_pickings(self, mo, picking_type):
        if not picking_type:
            return self.env["stock.picking"]
        return self.env["stock.picking"].sudo().search([
            ("picking_type_id", "=", picking_type.id),
            ("origin", "=", mo.name),
            ("state", "not in", ("done", "cancel")),
        ])

    @api.model
    def _validate_picking(self, picking):
        if not picking or picking.state in ("done", "cancel"):
            return
        if picking.state == "draft":
            picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            if move.state not in ("done", "cancel"):
                move.quantity = move.product_uom_qty
                move.picked = True
        picking.with_context(
            cancel_backorder=True, skip_sanity_check=True
        )._action_done()

    @api.model
    def _mark_mo_done(self, mo):
        if mo.state in ("done", "cancel"):
            return
        if mo.state == "draft":
            mo.action_confirm()
        mo.consumption = "flexible"
        mo.action_assign()
        mo.qty_producing = mo.product_qty
        for move in mo.move_raw_ids:
            if move.state not in ("done", "cancel"):
                move.quantity = move.product_uom_qty
                move.picked = True
        for move in mo.move_finished_ids:
            if move.product_id != mo.product_id and move.state not in ("done", "cancel"):
                move.quantity = move.product_uom_qty
                move.picked = True
        mo.with_context(skip_redirection=True).button_mark_done()
        if mo.state != "done":
            raise UserError(
                "Could not complete %s automatically; check its components."
                % mo.name
            )

    @api.model
    def _apply_count(self, product, location, count):
        Quant = self.env["stock.quant"].sudo()
        current = sum(Quant.search([
            ("product_id", "=", product.id),
            ("location_id", "=", location.id),
        ]).mapped("quantity"))
        delta = count - current
        if abs(delta) > 1e-9:
            Quant._update_available_quantity(product, location, delta)


class GabionCutOperationLine(models.TransientModel):
    _name = "gabion.cut.operation.line"
    _description = "Offcut to store"

    operation_id = fields.Many2one(
        "gabion.cut.operation", required=True, ondelete="cascade"
    )
    product_id = fields.Many2one("product.product", string="Offcut", readonly=True)
    qty = fields.Float(string="Qty", readonly=True)
    existing = fields.Char(string="Existing stock at", readonly=True)
    location_id = fields.Many2one(
        "stock.location",
        string="Store to bay",
        domain="[('usage', '=', 'internal')]",
    )
    count = fields.Float(
        string="Count (optional)",
        help="The total counted at that bay after storing, if you counted.",
    )
