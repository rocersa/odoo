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
    gabion_store_available = fields.Boolean(
        string="Can Store at Location",
        compute="_compute_gabion_store_available",
        help="True for an open delivery order (an internal-to-customer outgoing "
             "pick) whose stock is reserved and waiting to leave.",
    )
    gabion_store_location_id = fields.Many2one(
        "stock.location",
        string="Stored at",
        readonly=True,
        copy=False,
        help="Where the whole order's stock sits while it waits to leave.",
    )
    gabion_store_badge = fields.Char(
        string="Location",
        compute="_compute_gabion_store_badge",
        help="List badge for where the order is stored while it waits.",
    )

    @api.depends("state", "gabion_store_location_id")
    def _compute_gabion_store_badge(self):
        for picking in self:
            location = picking.gabion_store_location_id
            if location and picking.state not in ("done", "cancel"):
                picking.gabion_store_badge = "In %s" % location.name
            else:
                picking.gabion_store_badge = False

    @api.depends(
        "state",
        "picking_type_id.code",
        "location_id.usage",
        "location_dest_id.usage",
    )
    def _compute_gabion_store_available(self):
        for picking in self:
            picking.gabion_store_available = bool(
                picking.state in ("confirmed", "assigned", "waiting")
                and picking.picking_type_id.code == "outgoing"
                and picking.location_dest_id.usage == "customer"
                and (not picking.location_id or picking.location_id.usage == "internal")
            )

    gabion_operation_sheet = fields.Text(
        string="Operation Sheet",
        compute="_compute_gabion_operation_sheet",
        help="The one-page yard operation sheet: fetch, cuts, offcuts to store, dispatch.",
    )

    @api.depends(
        "move_ids",
        "move_ids.move_line_ids.location_id",
        "move_ids.move_line_ids.quantity",
        "sale_id",
        "origin",
        "carrier_id",
    )
    def _compute_gabion_operation_sheet(self):
        Production = self.env["mrp.production"].sudo()
        for picking in self:
            picking.gabion_operation_sheet = picking._gabion_build_operation_sheet(Production)

    def _gabion_move_source_lines(self, move):
        """Reserved move lines that actually hold the stock for ``move``.

        On a multi-step warehouse an MO raw move is reserved on the upstream
        Pick Components move (``move_orig_ids``), not on the raw move itself,
        so follow the origin chain until reserved lines are found.
        """
        seen = set()
        pending = [move]
        lines = self.env["stock.move.line"]
        while pending:
            current = pending.pop(0)
            if current.id in seen:
                continue
            seen.add(current.id)
            current_lines = current.move_line_ids.filtered(
                lambda line: line.quantity_product_uom > 0
            )
            if current_lines:
                lines |= current_lines
            else:
                pending.extend(current.move_orig_ids)
        return lines

    def _gabion_move_source_location(self, move):
        """The upstream internal location a move ultimately draws from."""
        seen = set()
        current = move
        location = move.location_id
        while current and current.id not in seen:
            seen.add(current.id)
            if current.location_id:
                location = current.location_id
            if not current.move_orig_ids:
                break
            current = current.move_orig_ids[:1]
        return location

    def _gabion_move_source_locations(self, move):
        """Return ``[(location, quantity)]`` for where a move's stock sits."""
        sources = {}
        for line in self._gabion_move_source_lines(move):
            location = line.location_id
            if not location:
                continue
            sources[location] = (
                sources.get(location, 0.0) + line.quantity_product_uom
            )
        quantity = move.product_uom_qty
        remainder = quantity - sum(sources.values())
        if remainder > 1e-6 or not sources:
            location = self._gabion_move_source_location(move)
            if not location:
                return []
            add = remainder if sources else quantity
            sources[location] = sources.get(location, 0.0) + add
        return list(sources.items())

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

        def add_fetch(product, location, quantity):
            key = (product.id, location.id if location else 0)
            entry = fetch.setdefault(key, {
                "product": product,
                "location": location,
                "quantity": 0.0,
            })
            entry["quantity"] += quantity

        for mo in mos:
            for move in mo.move_raw_ids:
                source_ids.add(move.product_id.id)
                for location, quantity in self._gabion_move_source_locations(move):
                    add_fetch(move.product_id, location, quantity)
        # Order lines covered from stock (helicals, exact panels) - not produced by a cut.
        for move in self.move_ids:
            if move.product_id.id in produced_ids:
                continue
            for location, quantity in self._gabion_move_source_locations(move):
                add_fetch(move.product_id, location, quantity)
        if not fetch:
            out.append("  (nothing)")
        entries = sorted(
            fetch.values(),
            key=lambda entry: (
                entry["product"].display_name or "",
                entry["location"].complete_name if entry["location"] else "",
            ),
        )
        for entry in entries:
            product = entry["product"]
            location = entry["location"]
            where = " [%s]" % location.name if location else ""
            tag = "   (cut source)" if product.id in source_ids else ""
            out.append("  %-5g x %s%s%s" % (
                entry["quantity"],
                product.default_code or product.display_name,
                where,
                tag,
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
            action["domain"] = picking_type._au_picking_domain()
            context = dict(action.get("context") or {})
            context.pop("search_default_picking_type_id", None)
            context.pop("picking_type_id", None)
            action["context"] = context
        return action

    def action_gabion_store_at(self):
        """Open the wizard that stores this delivery order at a location."""
        self.ensure_one()
        self._check_gabion_store_at()
        return {
            "type": "ir.actions.act_window",
            "name": "Store order at a location",
            "res_model": "gabion.delivery.relocate",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_picking_id": self.id,
                "default_location_id": (
                    self.gabion_store_location_id.id or self.location_id.id
                ),
            },
        }

    def _check_gabion_store_at(self):
        self.ensure_one()
        if not (self.company_id and self.company_id.gabion_cut_enabled):
            raise UserError("The Gabion tools are not enabled for this company.")
        if self.env.company != self.company_id:
            raise UserError(
                "This pick belongs to %s. Switch to that company to store it."
                % self.company_id.name
            )
        if self.state not in ("confirmed", "assigned", "waiting"):
            raise UserError(
                "Store the order while it is waiting to leave, not when "
                "it is %s." % self.state
            )
        if self.picking_type_id.code != "outgoing":
            raise UserError("Only an outbound delivery can be stored.")
        if self.location_dest_id.usage != "customer":
            raise UserError("Only a pick that delivers to a customer can be stored.")
        if self.location_id and self.location_id.usage != "internal":
            raise UserError("The order is not in an internal location.")

    def _gabion_store_order_at(self, destination):
        """Move the order's stock to ``destination`` under its source location.

        The delivery keeps its source (the output) and only the stock and the
        reservation move down into the chosen bay. Odoo reserves a move from its
        source and all its child locations, so the picking stays Ready and
        dispatch still takes the stock from where it actually sits.
        """
        self.ensure_one()
        self._check_gabion_store_at()
        source = self.location_id
        if not source:
            raise UserError("The order has no source location to move from.")
        if destination.usage != "internal":
            raise UserError("Choose an internal location to store the order in.")
        if destination.company_id and destination.company_id != self.company_id:
            raise UserError("Choose a location in the order's company.")
        if not destination._child_of(source):
            raise UserError(
                "Choose a location under %s so the delivery can still reserve "
                "its stock." % source.complete_name
            )
        current_locations = self.move_line_ids.location_id
        if current_locations and set(current_locations.ids) == {destination.id}:
            raise UserError("The order is already at %s." % destination.display_name)

        # What the lines hold now, per current location/product/lot/package/owner.
        stock = {}
        for line in self.move_line_ids:
            quantity = line.quantity_product_uom
            if not quantity or not line.product_id.is_storable:
                continue
            key = (
                line.location_id.id,
                line.product_id.id,
                line.lot_id.id,
                line.package_id.id,
                line.owner_id.id,
            )
            bucket = stock.setdefault(key, {
                "location": line.location_id,
                "product": line.product_id,
                "lot": line.lot_id,
                "package": line.package_id,
                "owner": line.owner_id,
                "quantity": 0.0,
            })
            bucket["quantity"] += quantity

        # Move the quantity (leaving the reservations) to the bay. Writing each
        # move line's source then moves its reservation with it, without
        # touching the move, so the picking state does not change.
        Quant = self.env["stock.quant"].sudo()
        for bucket in stock.values():
            quant_vals = {
                "lot_id": bucket["lot"],
                "package_id": bucket["package"],
                "owner_id": bucket["owner"],
            }
            Quant._update_available_quantity(
                bucket["product"], bucket["location"],
                quantity=-bucket["quantity"], **quant_vals
            )
            Quant._update_available_quantity(
                bucket["product"], destination,
                quantity=bucket["quantity"], **quant_vals
            )

        self.move_line_ids.write({"location_id": destination.id})
        if self.state in ("confirmed", "waiting"):
            # Defensive: if moving the lines dropped the assignment, reserve
            # again from the delivery's source, which includes the bay.
            self.action_assign()
        self.write({"gabion_store_location_id": destination.id})
        self.message_post(body=(
            "Stored at: %s (%s)"
            % (destination.complete_name, self.env.user.name)
        ))
        return True
