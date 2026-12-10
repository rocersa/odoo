# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    gabion_cut_company_enabled = fields.Boolean(
        related="company_id.gabion_cut_enabled",
        string="Gabion Cut Enabled",
        help="The cut tools show only when the company setting is on.",
    )
    gabion_cut_available = fields.Boolean(
        string="Manufacture Possible",
        compute="_compute_gabion_cut",
        help="Every short panel line can be cut from a source panel in stock.",
    )
    gabion_cut_summary = fields.Char(
        string="Cut Option",
        compute="_compute_gabion_cut",
    )
    gabion_cut_preview = fields.Text(
        string="Cut Plan Preview",
        compute="_compute_gabion_cut",
    )
    gabion_cut_mo_count = fields.Integer(
        string="Cut MOs",
        compute="_compute_gabion_cut_mo_count",
    )

    def _gabion_cut_mo_domain(self):
        """MOs made for this pick.

        Match the destination pick directly, and also the plan reference
        (`CUT/<pick>/<source>`) so MOs created before `gabion_pick_id` existed
        still appear.
        """
        self.ensure_one()
        return [
            ("state", "!=", "cancel"),
            "|",
            ("gabion_pick_id", "=", self.id),
            ("gabion_plan_ref", "=like", "CUT/%s/%%" % self.name),
        ]

    @api.depends("state")
    def _compute_gabion_cut_mo_count(self):
        Production = self.env["mrp.production"]
        for picking in self:
            if not (picking.company_id and picking.company_id.gabion_cut_enabled):
                picking.gabion_cut_mo_count = 0
                continue
            picking.gabion_cut_mo_count = Production.search_count(
                picking._gabion_cut_mo_domain()
            )

    def action_gabion_cut_mos(self):
        """Breadcrumb from the pick to the manufacturing orders made for it."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Cut MOs: %s" % self.name,
            "res_model": "mrp.production",
            "view_mode": "list,form",
            "domain": self._gabion_cut_mo_domain(),
            "context": {"default_gabion_pick_id": self.id},
            "target": "current",
        }

    @api.depends("state", "move_ids.product_id", "move_ids.product_uom_qty",
                 "move_ids.quantity", "location_id")
    def _compute_gabion_cut(self):
        planner = self.env["gabion.cut"]
        for picking in self:
            if not (picking.company_id and picking.company_id.gabion_cut_enabled):
                picking.gabion_cut_available = False
                picking.gabion_cut_summary = ""
                picking.gabion_cut_preview = ""
                continue
            if (
                picking.state not in ("confirmed", "assigned", "waiting")
                or not picking.move_ids
            ):
                picking.gabion_cut_available = False
                picking.gabion_cut_summary = ""
                picking.gabion_cut_preview = ""
                continue
            plan = planner.plan_picking(picking)
            picking.gabion_cut_available = plan["available"]
            picking.gabion_cut_summary = plan["summary"]
            picking.gabion_cut_preview = plan["text"]

    def _gabion_source_location(self):
        self.ensure_one()
        location = self.location_id
        if not location and self.picking_type_id.default_location_src_id:
            location = self.picking_type_id.default_location_src_id
        if not location:
            location = self.picking_type_id.warehouse_id.lot_stock_id
        return location

    def action_gabion_plan(self):
        self.ensure_one()
        if not (self.company_id and self.company_id.gabion_cut_enabled):
            raise UserError("The Gabion cut plan is not enabled for this company.")
        plan = self.env["gabion.cut.plan"].create({
            "picking_id": self.id,
            "scope": "picking",
            "company_id": self.company_id.id,
            "location_id": self._gabion_source_location().id,
        })
        plan.action_compute()
        return {
            "type": "ir.actions.act_window",
            "name": "Cut plan: %s" % self.name,
            "res_model": "gabion.cut.plan",
            "res_id": plan.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_gabion_create_cut_orders(self):
        self.ensure_one()
        if not (self.company_id and self.company_id.gabion_cut_enabled):
            raise UserError("The Gabion cut plan is not enabled for this company.")
        if self.state not in ("confirmed", "assigned", "waiting"):
            raise UserError("Create cut MOs on an open delivery.")
        planner = self.env["gabion.cut"]
        plan = planner.plan_picking(self)
        mos = planner.create_from_plan(plan["lines"])
        if not mos:
            raise UserError("Nothing to cut: the delivery is covered from stock.")
        self.message_post(body="Created %s cut MO(s): %s" % (
            len(mos), ", ".join(mos.mapped("name"))
        ))
        return {
            "type": "ir.actions.act_window",
            "name": "Cut MOs",
            "res_model": "mrp.production",
            "view_mode": "list,form",
            "domain": [("id", "in", mos.ids)],
            "target": "current",
        }
