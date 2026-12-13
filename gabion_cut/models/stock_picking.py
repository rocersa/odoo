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
    gabion_cut_here = fields.Boolean(
        string="Gabion Cut in Active Company",
        compute="_compute_gabion_cut_here",
        help="True only when the record belongs to the active company and that "
             "company has the Gabion cut plan enabled. Stops cross-company runs.",
    )

    @api.depends("company_id")
    def _compute_gabion_cut_here(self):
        for picking in self:
            picking.gabion_cut_here = bool(
                picking.company_id
                and picking.env.company == picking.company_id
                and picking.company_id.gabion_cut_enabled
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
    gabion_operation_sheet = fields.Text(
        string="Operation Sheet",
        compute="_compute_gabion_operation_sheet",
        help="The one-page yard operation sheet: fetch, cuts, offcuts to store, dispatch.",
    )

    @api.depends("move_ids", "sale_id", "origin", "carrier_id")
    def _compute_gabion_operation_sheet(self):
        Production = self.env["mrp.production"].sudo()
        for picking in self:
            picking.gabion_operation_sheet = picking._gabion_build_operation_sheet(Production)

    def _gabion_build_operation_sheet(self, Production):
        self.ensure_one()
        mos = Production.search([("gabion_pick_id", "=", self.id)])
        produced_ids = set(mos.move_finished_ids.product_id.ids)

        out = [
            "OPERATION   %s" % self.name,
            "Order       %s" % (self.sale_id.name or self.origin or "-"),
            "Carrier     %s" % (self.carrier_id.name or "-"),
            "Deliver to  %s" % (self.location_dest_id.display_name or "-"),
            "",
            "FETCH FROM STOCK",
        ]
        source_ids = set()
        fetch = {}
        for mo in mos:
            for move in mo.move_raw_ids:
                source_ids.add(move.product_id.id)
                fetch[move.product_id] = fetch.get(move.product_id, 0.0) + move.product_uom_qty
        # Order lines covered from stock (helicals, exact panels) - not produced by a cut.
        for move in self.move_ids:
            if move.product_id.id in produced_ids:
                continue
            fetch[move.product_id] = fetch.get(move.product_id, 0.0) + move.product_uom_qty
        if not fetch:
            out.append("  (nothing)")
        for product in sorted(fetch, key=lambda p: p.display_name or ""):
            tag = "   (cut source)" if product.id in source_ids else ""
            out.append("  %-5g x %s%s" % (
                fetch[product], product.default_code or product.display_name, tag
            ))

        out += ["", "CUTS"]
        offcuts = []
        for mo in mos:
            for line in mo.cut_line_ids:
                out.append("  " + (line.pattern or ""))
                if line.offcut_id:
                    offcuts.append(line)

        out += ["", "OFFCUTS TO STORE  (write BAY and COUNT on this sheet)"]
        if not offcuts:
            out.append("  (none)")
        for line in offcuts:
            out.append(
                "  %-5g x %-20s existing: %-28s BAY: ____________  COUNT: ______"
                % (
                    line.offcut_qty,
                    line.offcut_id.default_code or line.offcut_id.display_name,
                    line.offcut_stock or "",
                )
            )

        out += ["", "DISPATCH", "  Move the order to the output; record dispatch when it leaves."]
        text = "\n".join(out)
        # The PDF engine mangles the fancy glyphs (× → —) into mojibake, so the
        # printed sheet is plain ASCII; the on-screen cut lines keep the glyphs.
        for fancy, plain in (("×", "x"), ("→", "->"), ("—", "-"), ("–", "-"), ("…", "...")):
            text = text.replace(fancy, plain)
        return text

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

    def action_gabion_operation(self):
        """Open the one-operation capture form for this order pick."""
        self.ensure_one()
        if not (self.company_id and self.company_id.gabion_cut_enabled):
            raise UserError("The Gabion cut plan is not enabled for this company.")
        if self.env.company != self.company_id:
            raise UserError(
                "This pick belongs to %s. Switch to that company to run the "
                "operation, so the MOs and pick are all in one company."
                % self.company_id.name
            )
        # Ensure the cut MOs exist (idempotent per pick/source), so the operation
        # is the single entry point: create the MOs, capture the paper notes, post.
        planner = self.env["gabion.cut"]
        plan = planner.plan_picking(self)
        if plan["lines"]:
            planner.create_from_plan(plan["lines"])
        Production = self.env["mrp.production"].sudo()
        mos = Production.search([
            ("gabion_pick_id", "=", self.id),
            ("state", "not in", ("done", "cancel")),
        ])
        lines = []
        for mo in mos:
            for line in mo.cut_line_ids:
                if line.offcut_id:
                    lines.append((0, 0, {
                        "product_id": line.offcut_id.id,
                        "qty": line.offcut_qty,
                        "existing": line.offcut_stock,
                    }))
        operation = self.env["gabion.cut.operation"].create({
            "picking_id": self.id,
            "line_ids": lines,
        })
        return {
            "type": "ir.actions.act_window",
            "name": "Operation: %s" % self.name,
            "res_model": "gabion.cut.operation",
            "res_id": operation.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_gabion_dispatch(self):
        """Record dispatch: validate the outbound delivery when the parcel leaves."""
        self.ensure_one()
        if not (self.company_id and self.company_id.gabion_cut_enabled):
            raise UserError("The Gabion cut plan is not enabled for this company.")
        if self.env.company != self.company_id:
            raise UserError(
                "This pick belongs to %s. Switch to that company to dispatch."
                % self.company_id.name
            )
        if not self.sale_id:
            raise UserError("This pick is not linked to a sales order.")
        out = self.env["stock.picking"].search([
            ("company_id", "=", self.company_id.id),
            ("sale_id", "=", self.sale_id.id),
            ("picking_type_code", "=", "outgoing"),
            ("location_dest_id.usage", "=", "customer"),
            ("state", "not in", ("done", "cancel")),
        ])
        if not out:
            raise UserError(
                "No outbound delivery to dispatch for %s." % self.sale_id.name
            )
        operation = self.env["gabion.cut.operation"]
        for picking in out:
            operation._validate_picking(picking)
        self.message_post(body="Dispatched: %s" % ", ".join(out.mapped("name")))
        return True

    def get_action_click_graph(self):
        """Keep a graph click combined across the AU group's operation types."""
        action = super().get_action_click_graph()
        PickingType = self.env["stock.picking.type"]
        pt_id = (
            self.env.context.get("search_default_picking_type_id")
            or self.env.context.get("picking_type_id")
        )
        if not pt_id:
            return action
        try:
            picking_type = PickingType.browse(int(pt_id))
        except (TypeError, ValueError):
            return action
        if picking_type.au_overview_group:
            action["domain"] = [
                ("picking_type_id", "in", picking_type._au_sibling_ids()),
            ]
            context = dict(action.get("context") or {})
            context.pop("search_default_picking_type_id", None)
            context.pop("picking_type_id", None)
            action["context"] = context
        return action
