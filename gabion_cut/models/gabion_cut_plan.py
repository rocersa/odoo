# -*- coding: utf-8 -*-

from odoo import api, fields, models


class GabionCutPlan(models.TransientModel):
    _name = "gabion.cut.plan"
    _description = "Gabion Cut Plan"

    picking_id = fields.Many2one("stock.picking", string="Delivery")
    scope = fields.Selection(
        [("picking", "This delivery"), ("all", "All open picks")],
        default="picking",
        required=True,
    )
    company_id = fields.Many2one("res.company", required=True)
    location_id = fields.Many2one("stock.location", string="Source location")
    line_ids = fields.One2many("gabion.cut.plan.line", "plan_id", string="Lines")
    summary = fields.Char(readonly=True)
    preview = fields.Text(readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        if not values.get("company_id"):
            planner = self.env["gabion.cut"]
            company = planner._target_company()
            values["company_id"] = company.id
            values.setdefault("location_id", planner._default_location(company).id)
        return values

    def action_compute(self):
        self.ensure_one()
        planner = self.env["gabion.cut"]
        if self.scope == "all" or not self.picking_id:
            # Each pick carries its own source location; do not force one.
            plan = planner.plan_all(self.company_id)
        else:
            plan = planner.plan_picking(self.picking_id)
        self.line_ids.unlink()
        self.env["gabion.cut.plan.line"].create([
            dict(line, plan_id=self.id) for line in plan["lines"]
        ])
        self.write({
            "summary": plan["summary"],
            "preview": plan["text"],
        })
        return True

    def action_create_orders(self):
        self.ensure_one()
        if not self.line_ids:
            self.action_compute()
        lines = []
        for line in self.line_ids:
            lines.append({
                "picking_id": line.picking_id.id,
                "product_id": line.product_id.id,
                "qty_needed": line.qty_needed,
                "qty_from_stock": line.qty_from_stock,
                "qty_to_cut": line.qty_to_cut,
                "source_id": line.source_id.id,
                "source_qty": line.source_qty,
                "pieces_per_source": line.pieces_per_source,
                "offcut_id": line.offcut_id.id,
                "offcut_qty": line.offcut_qty,
                "offcut_code": line.offcut_code,
                "score": line.score,
            })
        mos = self.env["gabion.cut"].create_from_plan(lines)
        if not mos:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": "Cut MOs",
            "res_model": "mrp.production",
            "view_mode": "list,form",
            "domain": [("id", "in", mos.ids)],
            "target": "current",
        }

    @api.model
    def action_open_global(self):
        planner = self.env["gabion.cut"]
        company = planner._target_company()
        plan = self.create({
            "scope": "all",
            "company_id": company.id,
            "location_id": planner._default_location(company).id,
        })
        plan.action_compute()
        return {
            "type": "ir.actions.act_window",
            "name": "Plan all open picks",
            "res_model": "gabion.cut.plan",
            "res_id": plan.id,
            "view_mode": "form",
            "target": "current",
        }


class GabionCutPlanLine(models.TransientModel):
    _name = "gabion.cut.plan.line"
    _description = "Gabion Cut Plan Line"
    _order = "plan_id, picking_id, id"

    plan_id = fields.Many2one("gabion.cut.plan", required=True, ondelete="cascade")
    picking_id = fields.Many2one("stock.picking", string="Delivery")
    product_id = fields.Many2one("product.product", string="Part")
    qty_needed = fields.Float(string="Needed")
    qty_from_stock = fields.Float(string="From stock")
    qty_to_cut = fields.Float(string="To cut")
    source_id = fields.Many2one("product.product", string="Source panel")
    source_qty = fields.Float(string="Sources")
    pieces_per_source = fields.Integer(string="Parts / source")
    offcut_id = fields.Many2one("product.product", string="Offcut")
    offcut_qty = fields.Float(string="Offcut qty")
    offcut_code = fields.Char(string="Offcut code")
    score = fields.Float(string="Score")
    serves = fields.Char(string="Also serves")
    note = fields.Char()
