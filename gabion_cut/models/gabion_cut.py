# -*- coding: utf-8 -*-
"""The experiment planner and the MO writer.

The optimiser is not rebuilt here. This is the Odoo half of option C: the
steel app would push a plan, and this module turns one merged cut group into a
visible, per-PO manufacturing order. For the staging experiment the planner is
a small Python stub so the pick can show its manufacturing option without the
steel app; it reads Odoo quants and the open demand and applies the same
global-demand bias the steel engine will use.

Nothing here auto-validates. `create_cut_order` leaves the MO open; a person
marks it done.
"""

import math
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from .cut_utils import (
    KERF_MM,
    QUOTE_WEIGHT,
    can_cut,
    offcut_code,
    score_option,
    usable_offcut,
    yield_options,
)

# Active delivery states. A pick that is done or cancelled is not demand.
OPEN_PICKING_STATES = ("confirmed", "assigned", "waiting")
# A quotation is a demand signal, not a commitment; it is counted at this
# weight. `draft` and `sent` are the quotation states a salesperson can still
# change.
QUOTATION_STATES = ("draft", "sent")


class GabionCut(models.AbstractModel):
    _name = "gabion.cut"
    _description = "Gabion Cut Planner"

    # ------------------------------------------------------------------
    # Lookups
    # ------------------------------------------------------------------
    @api.model
    def _target_company(self, company=None):
        if company:
            return company if isinstance(company, models.BaseModel) else self.env["res.company"].browse(company)
        gabion = self.env["res.company"].search(
            [("name", "ilike", "Gabion1 AU")], limit=1
        )
        return gabion or self.env.company

    @api.model
    def _warehouse(self, company):
        warehouse = self.env["stock.warehouse"].search(
            [("company_id", "=", company.id)], limit=1
        )
        if not warehouse:
            raise UserError("No warehouse for %s." % company.display_name)
        return warehouse

    @api.model
    def _default_location(self, company):
        return self._warehouse(company).lot_stock_id

    @api.model
    def _mrp_type(self, company):
        warehouse = self._warehouse(company)
        picking_type = warehouse.manu_type_id
        if not picking_type:
            picking_type = self.env["stock.picking.type"].search(
                [("code", "=", "mrp_operation"), ("company_id", "=", company.id)],
                limit=1,
            )
        if not picking_type:
            raise UserError("No manufacturing operation type for %s." % company.display_name)
        return picking_type

    @api.model
    def _panel_product(self, product):
        return bool(product and product.gabion_is_panel)

    @api.model
    def _product_by_code(self, code, company=None):
        if not code:
            return self.env["product.product"]
        domain = [("default_code", "=", code)]
        if company:
            domain += ["|", ("company_id", "=", company.id), ("company_id", "=", False)]
        return self.env["product.product"].search(domain, limit=1)

    @api.model
    def _offcut_product(self, offcut_dims, gauge, company):
        """The catalogue product for a raw offcut, either orientation.

        Catalogue codes are long-edge first (`Gab5.2-1050-450`), but a remainder
        can be short-edge first after a cut along the other axis (`450 x 1050`).
        Try the code as the remainder is measured, then its swapped twin, and
        return the matched product together with the code that found it.
        """
        code = offcut_code(offcut_dims, gauge)
        product = self._product_by_code(code, company)
        if product:
            return product, code
        swapped = offcut_code((offcut_dims[1], offcut_dims[0]), gauge)
        if swapped and swapped != code:
            product = self._product_by_code(swapped, company)
            if product:
                return product, swapped
        return self.env["product.product"], None

    @api.model
    def _available(self, product, location):
        return self.env["stock.quant"]._get_available_quantity(product, location)

    # ------------------------------------------------------------------
    # Demand
    # ------------------------------------------------------------------
    @api.model
    def _open_demand(self, company):
        """Every open delivery line plus quotations, as weighted demand.

        Returns a list of dicts: `product_id`, `qty`, `weight`, `picking_id`,
        `sale_id`, `label`, `location_id`, `quote`.
        """
        demand = []
        pickings = self.env["stock.picking"].search([
            ("company_id", "=", company.id),
            ("state", "in", OPEN_PICKING_STATES),
            ("picking_type_code", "in", ("outgoing", "internal")),
        ])
        for picking in pickings:
            for move in picking.move_ids:
                if move.state in ("done", "cancel"):
                    continue
                if not move.product_id.gabion_is_panel:
                    continue
                remaining = move.product_uom_qty - move.quantity
                if remaining <= 0:
                    continue
                demand.append({
                    "product_id": move.product_id.id,
                    "qty": remaining,
                    "weight": 1.0,
                    "picking_id": picking.id,
                    "sale_id": picking.sale_id.id or False,
                    "label": picking.name,
                    "location_id": move.location_id.id or picking.location_id.id,
                    "quote": False,
                })
        quotations = self.env["sale.order"].search([
            ("company_id", "=", company.id),
            ("state", "in", QUOTATION_STATES),
        ])
        for order in quotations:
            for line in order.order_line:
                if line.display_type:
                    continue
                if not line.product_id.gabion_is_panel:
                    continue
                if line.product_uom_qty <= 0:
                    continue
                demand.append({
                    "product_id": line.product_id.id,
                    "qty": line.product_uom_qty,
                    "weight": QUOTE_WEIGHT,
                    "picking_id": False,
                    "sale_id": order.id,
                    "label": order.name,
                    "location_id": self._default_location(company).id,
                    "quote": True,
                })
        return demand

    @api.model
    def _demand_weights(self, demand):
        weights = defaultdict(float)
        for line in demand:
            weights[line["product_id"]] += line["qty"] * line["weight"]
        return weights

    @api.model
    def _offcut_serves(self, offcut_dims, weights):
        """True when an open demand line can be cut from this offcut."""
        if not usable_offcut(offcut_dims):
            return False
        for product_id, qty in weights.items():
            if qty <= 0:
                continue
            product = self.env["product.product"].browse(product_id)
            if product.gabion_is_panel and can_cut(
                offcut_dims, (product.gabion_length_mm, product.gabion_height_mm)
            ):
                return True
        return False

    # ------------------------------------------------------------------
    # Planning
    # ------------------------------------------------------------------
    @api.model
    def _source_candidates(self, location, part, working):
        """Panel products with positive working stock at `location`."""
        products = self.env["product.product"].search([
            ("gabion_is_panel", "=", True),
            ("is_storable", "=", True),
        ])
        for source in products:
            if source == part:
                continue
            # A cut keeps the gauge: a 4.5 mm part cannot come from a 3 mm panel.
            if abs(source.gabion_gauge_mm - part.gabion_gauge_mm) > 1e-6:
                continue
            if working.get((location.id, source.id), 0.0) <= 0:
                continue
            if not yield_options(
                (source.gabion_length_mm, source.gabion_height_mm),
                (part.gabion_length_mm, part.gabion_height_mm),
                cover=1,
            ):
                continue
            yield source

    @api.model
    def _best_option(self, part, need, location, working, weights, picking_id,
                     produced_offcuts=None):
        """Best (source, option) for cutting `need` of `part` at `location`."""
        best = None
        produced_offcuts = produced_offcuts or {}
        # The bias must not count the current pick against itself: only the
        # *other* open demand should reward a cut.
        other_weights = dict(weights)
        if picking_id:
            for line in self._current_demand_for(picking_id):
                product_id = line["product_id"]
                other_weights[product_id] = max(
                    0.0,
                    other_weights.get(product_id, 0.0) - line["qty"] * line["weight"],
                )
        other_demand = other_weights.get(part.id, 0.0)
        for source in self._source_candidates(location, part, working):
            source_demand = other_weights.get(source.id, 0.0)
            source_dims = (source.gabion_length_mm, source.gabion_height_mm)
            for option in yield_options(
                source_dims,
                (part.gabion_length_mm, part.gabion_height_mm),
                cover=1,
            ):
                source_qty = int(math.ceil(need / option["pieces"]))
                covered = min(need, source_qty * option["pieces"])
                offcut = option["offcut"]
                offcut_demand = self._offcut_serves(offcut, other_weights)
                # Waste: every saw cut loses a kerf strip; a remainder below
                # the usable threshold is lost too.
                other_axis = source_dims[0] if option["axis"] == "height" else source_dims[1]
                kerf_area = source_qty * option["pieces"] * KERF_MM * other_axis
                lost_area = kerf_area
                if offcut and not usable_offcut(offcut):
                    lost_area += source_qty * offcut[0] * offcut[1]
                source_area = (source.gabion_length_mm * source.gabion_height_mm) / 1_000_000.0
                option_score = score_option(
                    option,
                    source_qty,
                    source_area,
                    other_demand,
                    source_demand,
                    offcut_demand,
                    lost_area / 1_000_000.0,
                )
                # Prefer a panel the plan has already cut: its offcut is free
                # stock, and using it is what keeps two picks on one source.
                if (location.id, source.id) in produced_offcuts:
                    option_score += 5.0
                candidate = {
                    "source": source,
                    "option": option,
                    "source_qty": source_qty,
                    "covered": covered,
                    "offcut_demand": offcut_demand,
                    "score": option_score,
                }
                if best is None or candidate["score"] > best["score"]:
                    best = candidate
        return best

    @api.model
    def _current_demand_for(self, picking_id):
        picking = self.env["stock.picking"].browse(picking_id)
        return [
            line for line in self._open_demand(picking.company_id)
            if line["picking_id"] == picking.id
        ]

    @api.model
    def _working_stock(self, company, location=None, pickings=None):
        """Initial on-hand per (location, product) for the planned picks."""
        working = {}
        locations = self.env["stock.location"]
        if location:
            locations |= location
        for picking in pickings or self.env["stock.picking"]:
            if picking.location_id:
                locations |= picking.location_id
        if not locations:
            locations = self._default_location(company)
        # All panels plus any product the plan might cut from.
        products = self.env["product.product"].search([
            ("gabion_is_panel", "=", True),
        ])
        for loc in locations:
            for product in products:
                qty = self._available(product, loc)
                if qty:
                    working[(loc.id, product.id)] = qty
        return working

    @api.model
    def _plan(self, pickings, company, location=None):
        weights = self._demand_weights(self._open_demand(company))
        working = self._working_stock(company, location=location, pickings=pickings)
        produced_offcuts = {}
        lines = []
        shortages = []
        warnings = []
        for picking in pickings.sorted("id"):
            for move in picking.move_ids:
                if move.state in ("done", "cancel"):
                    continue
                product = move.product_id
                if not product.gabion_is_panel:
                    continue
                need = move.product_uom_qty - move.quantity
                if need <= 0:
                    continue
                loc = move.location_id or picking.location_id
                key = (loc.id, product.id)
                from_stock = min(need, working.get(key, 0.0))
                if from_stock:
                    working[key] = working.get(key, 0.0) - from_stock
                to_cut = need - from_stock
                if from_stock:
                    lines.append({
                        "picking_id": picking.id,
                        "product_id": product.id,
                        "qty_needed": need,
                        "qty_from_stock": from_stock,
                        "qty_to_cut": 0.0,
                        "source_id": False,
                        "source_qty": 0.0,
                        "pieces_per_source": 0,
                        "offcut_id": False,
                        "offcut_qty": 0.0,
                        "offcut_code": False,
                        "score": 0.0,
                        "serves": "",
                        "note": "Covered from stock",
                    })
                while to_cut > 0:
                    best = self._best_option(
                        product, to_cut, loc, working, weights, picking.id,
                        produced_offcuts=produced_offcuts,
                    )
                    if not best:
                        shortages.append("%s: %s x%s" % (
                            picking.name, product.default_code, to_cut
                        ))
                        lines.append({
                            "picking_id": picking.id,
                            "product_id": product.id,
                            "qty_needed": need,
                            "qty_from_stock": from_stock,
                            "qty_to_cut": to_cut,
                            "source_id": False,
                            "source_qty": 0.0,
                            "pieces_per_source": 0,
                            "offcut_id": False,
                            "offcut_qty": 0.0,
                            "offcut_code": False,
                            "score": 0.0,
                            "serves": "",
                            "note": "No source panel in stock can yield this part",
                        })
                        break
                    source = best["source"]
                    option = best["option"]
                    source_key = (loc.id, source.id)
                    working[source_key] = working.get(source_key, 0.0) - best["source_qty"]
                    covered = best["covered"]
                    # The cut produces the wanted part and, if the remainder is
                    # usable, an offcut that goes into stock for the next pick.
                    offcut = option["offcut"]
                    offcut_product = self.env["product.product"]
                    offcut_qty = 0.0
                    code = None
                    if offcut and usable_offcut(offcut):
                        offcut_product, code = self._offcut_product(
                            offcut, product.gabion_gauge_mm, company
                        )
                        if not offcut_product:
                            # The wanted part can still be cut; the raw remainder
                            # has no catalogue product in either orientation.
                            # That is a data gap, not a supply shortage, so it
                            # must not stop the pick reading "Manufacture
                            # Possible". The cut is recorded without the
                            # byproduct; the remainder is implicit loss.
                            warnings.append(
                                "%s: offcut %s has no product in either "
                                "orientation; the cut still runs, the remainder "
                                "is not recorded"
                                % (picking.name,
                                   offcut_code(offcut, product.gabion_gauge_mm))
                            )
                            code = None
                        else:
                            offcut_qty = best["source_qty"]
                            offcut_key = (loc.id, offcut_product.id)
                            working[offcut_key] = working.get(offcut_key, 0.0) + offcut_qty
                            produced_offcuts[offcut_key] = picking.name
                    serves = []
                    if best["offcut_demand"]:
                        serves.append("offcut feeds another open pick")
                    lines.append({
                        "picking_id": picking.id,
                        "product_id": product.id,
                        "qty_needed": need,
                        "qty_from_stock": from_stock,
                        "qty_to_cut": covered,
                        "source_id": source.id,
                        "source_qty": best["source_qty"],
                        "pieces_per_source": option["pieces"],
                        "offcut_id": offcut_product.id if offcut_product else False,
                        "offcut_qty": offcut_qty,
                        "offcut_code": code,
                        "score": best["score"],
                        "serves": "; ".join(serves),
                        "note": produced_offcuts.get(source_key)
                        and "Source is the offcut from %s" % produced_offcuts.get(source_key)
                        or "",
                    })
                    to_cut -= covered
        available = not shortages
        summary = self._summary(lines, shortages)
        return {
            "lines": lines,
            "shortages": shortages,
            "warnings": warnings,
            "available": available,
            "summary": summary,
            "text": self._text(lines, shortages, warnings),
            "company": company,
        }

    @api.model
    def _summary(self, lines, shortages):
        if not lines:
            return "No panel lines need planning."
        cuts = [line for line in lines if line["source_id"]]
        if not cuts:
            return "Every panel line is covered from stock."
        parts = sum(line["qty_to_cut"] for line in cuts)
        sources = sum(line["source_qty"] for line in cuts)
        if shortages:
            return "Can cut %s parts from %s source panels; %s line(s) short." % (
                _num(parts), _num(sources), len(shortages)
            )
        return "Can cut %s parts from %s source panels." % (
            _num(parts), _num(sources)
        )

    @api.model
    def _text(self, lines, shortages, warnings=()):
        out = []
        for line in lines:
            product = self.env["product.product"].browse(line["product_id"])
            if line["source_id"]:
                source = self.env["product.product"].browse(line["source_id"])
                out.append("%s: %s x%s from %s x%s%s" % (
                    self.env["stock.picking"].browse(line["picking_id"]).name,
                    product.default_code,
                    _num(line["qty_to_cut"]),
                    source.default_code,
                    _num(line["source_qty"]),
                    (" + offcut %s x%s" % (line["offcut_code"], _num(line["offcut_qty"])))
                    if line["offcut_code"] else "",
                ))
            elif line["qty_from_stock"]:
                out.append("%s: %s x%s from stock" % (
                    self.env["stock.picking"].browse(line["picking_id"]).name,
                    product.default_code,
                    _num(line["qty_from_stock"]),
                ))
            else:
                out.append("%s: %s SHORT" % (
                    self.env["stock.picking"].browse(line["picking_id"]).name,
                    product.default_code,
                ))
        if shortages:
            out.append("Short: " + "; ".join(shortages))
        if warnings:
            out.append("Note: " + "; ".join(warnings))
        return "\n".join(out)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    @api.model
    def plan_picking(self, picking):
        picking.ensure_one()
        if not picking.company_id.gabion_cut_enabled:
            raise UserError("The Gabion cut plan is not enabled for this company.")
        return self._plan(
            picking, picking.company_id, location=picking.location_id
        )

    @api.model
    def plan_all(self, company=None, location=None):
        company = self._target_company(company)
        if not company.gabion_cut_enabled:
            raise UserError("The Gabion cut plan is not enabled for this company.")
        pickings = self.env["stock.picking"].search([
            ("company_id", "=", company.id),
            ("state", "in", OPEN_PICKING_STATES),
            ("picking_type_code", "in", ("outgoing", "internal")),
        ])
        return self._plan(pickings, company, location=location)

    @api.model
    def create_cut_order(self, payload):
        """Create one MO for a merged cut group and return it.

        `payload`:
            picking_id, company_id, location_id
            source_id, source_qty
            outputs: [{product_id, qty}]
            offcuts: [{product_id, qty}]  (or a single `offcut` dict)
            cut_lines: [{source_id, source_qty, pieces_per_source,
                         output_id, output_qty, offcut_id, offcut_qty}]
            cut_minutes, edge_minutes
            origin, plan_ref
        """
        picking = self.env["stock.picking"].browse(payload["picking_id"])
        company = self.env["res.company"].browse(payload["company_id"])
        if not company.gabion_cut_enabled:
            raise UserError("The Gabion cut plan is not enabled for this company.")
        location = self.env["stock.location"].browse(payload["location_id"])
        # Multi-step manufacturing (Pick components -> Manufacture -> Store):
        # consume from the pre-production input, produce to the post-production
        # output, and create the component transfer from stock. With 1-step,
        # everything stays on the stock location as before.
        warehouse = picking.picking_type_id.warehouse_id or location.warehouse_id
        multi_step = bool(
            warehouse
            and warehouse.manufacture_steps != "mrp_one_step"
            and warehouse.pbm_loc_id
        )
        if multi_step:
            input_location = warehouse.pbm_loc_id
            output_location = (
                warehouse.sam_loc_id
                if warehouse.manufacture_steps == "pbm_sam" and warehouse.sam_loc_id
                else warehouse.lot_stock_id
            )
            stock_location = warehouse.lot_stock_id or location
        else:
            input_location = location
            output_location = location
            stock_location = location
        source = self.env["product.product"].browse(payload["source_id"])
        outputs = payload.get("outputs") or []
        if not outputs:
            raise UserError("A cut needs at least one output.")
        if payload.get("source_qty", 0) <= 0:
            raise UserError("A cut needs a source quantity.")
        if not source.gabion_is_panel:
            raise UserError("%s is not a gabion panel." % source.display_name)

        main = outputs[0]
        main_product = self.env["product.product"].browse(main["product_id"])
        picking_type = self._mrp_type(company)
        production_location = main_product.with_company(company).property_stock_production
        now = fields.Datetime.now()

        reference_ids = picking.reference_ids.ids
        sale_line = picking.move_ids.filtered(
            lambda move: move.product_id == main_product
        )[:1].sale_line_id
        group_name = payload.get("origin") or picking.sale_id.name or picking.origin or picking.name
        group = self.env["mrp.production.group"].create({"name": group_name})

        mo = self.env["mrp.production"].create({
            "product_id": main_product.id,
            "product_qty": main["qty"],
            "product_uom_id": main_product.uom_id.id,
            "bom_id": False,
            "picking_type_id": picking_type.id,
            "location_src_id": input_location.id,
            "location_dest_id": output_location.id,
            "origin": group_name,
            "date_start": now,
            "date_finished": now + timedelta(hours=1),
            "sale_line_id": sale_line.id or False,
            "reference_ids": [(6, 0, reference_ids)],
            "production_group_id": group.id,
            "gabion_plan_ref": payload.get("plan_ref") or picking.name,
            "gabion_pick_id": picking.id,
        })

        # Raw move: the source panel is consumed from the input location.
        raw_move = self.env["stock.move"].create({
            "origin": group_name,
            "product_id": source.id,
            "product_uom_qty": payload["source_qty"],
            "product_uom": source.uom_id.id,
            "location_id": input_location.id,
            "location_dest_id": production_location.id,
            "raw_material_production_id": mo.id,
            "picking_type_id": picking_type.id,
            "origin": group_name,
            "company_id": company.id,
            "reference_ids": [(6, 0, reference_ids)],
            "warehouse_id": input_location.warehouse_id.id,
        })

        # Confirm the MO before adding manual finished moves. In draft, Odoo's
        # `move_finished_ids` compute rebuilds the finished moves from the BoM
        # and deletes any manual one; a confirmed MO keeps them.
        mo.action_confirm()

        # Multi-step: generate the Pick Components transfer stock -> input and
        # chain it to the MO's raw move, so the source panels are picked from
        # stock when the MO is created.
        if multi_step:
            self._create_component_pick(
                mo, warehouse, source, payload["source_qty"], raw_move, group_name
            )

        # Finished moves go to the output location. With 1-step we chain them
        # straight to the delivery move; with multi-step the store step carries
        # them back to stock and the delivery picks from there, so no direct
        # chain (a chain across the store location would be wrong).
        link_delivery = not multi_step
        for output in outputs:
            product = self.env["product.product"].browse(output["product_id"])
            delivery_moves = self.env["stock.move"]
            if link_delivery:
                delivery_moves = picking.move_ids.filtered(
                    lambda move, p=product: move.product_id == p
                    and move.state not in ("done", "cancel")
                )
            main_moves = mo.move_finished_ids.filtered(
                lambda move, p=product: move.product_id == p
            )
            if main_moves:
                if delivery_moves:
                    main_moves.write({
                        "move_dest_ids": [(4, move.id) for move in delivery_moves],
                    })
                continue
            self._add_finished_move(
                mo, company, output_location, product, output["qty"],
                delivery_moves, group_name, picking_type, reference_ids,
            )

        # One cut group can leave more than one offcut (a cut pattern per output
        # line), so take a list; fall back to the single `offcut` key.
        offcuts = payload.get("offcuts")
        if offcuts is None:
            offcuts = [payload["offcut"]] if payload.get("offcut") else []
        for offcut in offcuts:
            if not offcut or not offcut.get("qty"):
                continue
            product = self.env["product.product"].browse(offcut["product_id"])
            # Offcuts (by-products) go back to stock, not to the output staging.
            self._add_finished_move(
                mo, company, stock_location, product, offcut["qty"],
                self.env["stock.move"], group_name, picking_type, reference_ids,
            )

        self._create_cut_lines(mo, payload, source, outputs)
        self._create_workorders(
            mo,
            payload.get("cut_minutes") or 1.0,
            payload.get("edge_minutes") or 1.0,
        )
        mo.action_assign()
        return mo

    @api.model
    def _create_component_pick(self, mo, warehouse, source, qty, raw_move, origin):
        """Create the Pick Components transfer Stock -> Pre-Production.

        Multi-step manufacturing normally generates this for a BoM-driven MO.
        Our cut MO is BoM-less with hand-made moves, so the module creates the
        transfer itself and chains it to the MO's raw move.
        """
        ptype = warehouse.pbm_type_id
        stock_loc = warehouse.lot_stock_id
        input_loc = warehouse.pbm_loc_id
        if not (ptype and stock_loc and input_loc):
            return self.env["stock.picking"]
        picking = self.env["stock.picking"].create({
            "picking_type_id": ptype.id,
            "location_id": stock_loc.id,
            "location_dest_id": input_loc.id,
            "origin": origin,
            "company_id": mo.company_id.id,
            "move_ids": [(0, 0, {
                "name": source.display_name,
                "product_id": source.id,
                "product_uom_qty": qty,
                "product_uom": source.uom_id.id,
                "location_id": stock_loc.id,
                "location_dest_id": input_loc.id,
                "company_id": mo.company_id.id,
                "origin": origin,
                "move_dest_ids": [(4, raw_move.id)],
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        return picking

    @api.model
    def _create_cut_lines(self, mo, payload, source, outputs):
        """Record each cut pattern on the MO for the shop floor.

        One row per source-to-output cut, carrying the offcut it leaves, so the
        MO shows "8 × 2100x1050 → 16 × 1050x750 + 8 × 1050x450 (2-up)" instead
        of a flat main-product/by-product list.
        """
        raw = payload.get("cut_lines")
        if not raw:
            main = outputs[0]
            offcuts = payload.get("offcuts") or []
            raw = [{
                "source_id": source.id,
                "source_qty": payload.get("source_qty", 0.0),
                "pieces_per_source": payload.get("pieces_per_source") or 0,
                "output_id": main["product_id"],
                "output_qty": main["qty"],
                "offcut_id": offcuts[0]["product_id"] if offcuts else False,
                "offcut_qty": offcuts[0]["qty"] if offcuts else 0.0,
            }]
        picking_id = payload.get("picking_id") or False
        for sequence, line in enumerate(raw, start=10):
            self.env["gabion.cut.line"].create({
                "production_id": mo.id,
                "sequence": sequence,
                "picking_id": picking_id,
                "source_id": line["source_id"],
                "source_qty": line["source_qty"],
                "pieces_per_source": line.get("pieces_per_source") or 0,
                "output_id": line["output_id"],
                "output_qty": line["output_qty"],
                "offcut_id": line.get("offcut_id") or False,
                "offcut_qty": line.get("offcut_qty") or 0.0,
            })

    @api.model
    def _add_finished_move(self, mo, company, location, product, qty,
                           delivery_moves, group_name, picking_type,
                           reference_ids):
        move = self.env["stock.move"].create({
            "origin": group_name,
            "product_id": product.id,
            "product_uom_qty": qty,
            "product_uom": product.uom_id.id,
            "location_id": product.with_company(company).property_stock_production.id,
            "location_dest_id": location.id,
            "production_id": mo.id,
            "picking_type_id": picking_type.id,
            "company_id": company.id,
            "reference_ids": [(6, 0, reference_ids)],
            "warehouse_id": location.warehouse_id.id,
            "move_dest_ids": [(4, move.id) for move in delivery_moves],
        })
        move._action_confirm()
        return move

    @api.model
    def _create_workorders(self, mo, cut_minutes, edge_minutes):
        # One operation, "Cut". The yard treats the saw cut and the edge run as
        # one cut, so the MO shows a single work order; the two time estimates
        # are added into its planned duration.
        self.env["mrp.workorder"].create({
            "production_id": mo.id,
            "workcenter_id": self._workcentre(mo.company_id).id,
            "name": "Cut",
            "sequence": 10,
            "duration_expected": cut_minutes + edge_minutes,
        })

    @api.model
    def _workcentre(self, company):
        """The single "Cut" work centre, reusing an older one if it exists."""
        Workcenter = self.env["mrp.workcenter"]
        domain = ["|", ("company_id", "=", company.id), ("company_id", "=", False)]
        centre = Workcenter.search([("name", "=", "Cut")] + domain, limit=1)
        if not centre:
            # Reuse the existing panel-saw resource rather than orphaning it, and
            # give it the single Cut identity the yard now sees.
            centre = Workcenter.search([("name", "=", "Panel saw")] + domain, limit=1)
        if not centre:
            return Workcenter.create({
                "name": "Cut",
                "code": "CUT",
                "company_id": company.id,
                "costs_hour": 60.0,
            })
        if centre.name != "Cut":
            centre.name = "Cut"
        return centre

    @api.model
    def create_from_plan(self, lines):
        """Create one MO per (picking, source) group from plan line dicts."""
        groups = defaultdict(list)
        for line in lines:
            if not line.get("source_id") or not line.get("qty_to_cut"):
                continue
            groups[(line["picking_id"], line["source_id"])].append(line)
        mos = self.env["mrp.production"]
        for (picking_id, source_id), group in groups.items():
            picking = self.env["stock.picking"].browse(picking_id)
            source = self.env["product.product"].browse(source_id)
            # One reference per (picking, source). A single picking can need two
            # source sizes, so a per-picking ref would make the second group look
            # "already created" and skip it.
            plan_ref = "CUT/%s/%s" % (
                picking.name, source.default_code or source_id
            )
            already = self.env["mrp.production"].search([
                ("gabion_plan_ref", "=", plan_ref),
                ("state", "not in", ("done", "cancel")),
            ], limit=1)
            if already:
                mos |= already
                continue
            outputs = [
                {"product_id": line["product_id"], "qty": line["qty_to_cut"]}
                for line in group
            ]
            # A group can leave one offcut per output line; record them all,
            # summed by product (two lines can leave the same size).
            offcut_qty = defaultdict(float)
            for line in group:
                if line.get("offcut_id") and line.get("offcut_qty"):
                    offcut_qty[line["offcut_id"]] += line["offcut_qty"]
            offcuts = [
                {"product_id": product_id, "qty": qty}
                for product_id, qty in offcut_qty.items()
            ]
            # One cut line per plan line (cut pattern), for the shop-floor tab.
            cut_lines = [{
                "source_id": source_id,
                "source_qty": line.get("source_qty", 0.0),
                "pieces_per_source": line.get("pieces_per_source") or 0,
                "output_id": line["product_id"],
                "output_qty": line["qty_to_cut"],
                "offcut_id": line.get("offcut_id") or False,
                "offcut_qty": line.get("offcut_qty") or 0.0,
            } for line in group]
            pieces = sum(line.get("pieces_per_source", 1) for line in group) or 1
            source_qty = sum(line.get("source_qty", 0.0) for line in group)
            mo = self.create_cut_order({
                "picking_id": picking.id,
                "company_id": picking.company_id.id,
                "location_id": picking.location_id.id,
                "source_id": source_id,
                "source_qty": source_qty,
                "outputs": outputs,
                "offcuts": offcuts,
                "cut_lines": cut_lines,
                "cut_minutes": max(1.0, source_qty * pieces * 0.5),
                "edge_minutes": max(1.0, 2.0 * len(outputs)),
                "origin": picking.sale_id.name or picking.origin or picking.name,
                "plan_ref": plan_ref,
            })
            mos |= mo
        return mos


def _num(value):
    if value == int(value):
        return str(int(value))
    return ("%g" % value)
