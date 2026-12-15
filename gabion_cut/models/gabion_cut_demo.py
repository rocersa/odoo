# -*- coding: utf-8 -*-
"""Staging-only seed for the cut-plan experiment.

Run from **Gabion Cut > Staging demo > Load test data** on the branch build.
It is idempotent: products are matched by internal reference, the stocktake is
set to the counted quantity, and the demo orders are matched by
`client_order_ref` / `origin`.
"""

import csv

from odoo import api, models
from odoo.exceptions import UserError
from odoo.tools.misc import file_path

from .cut_utils import parse_panel_code

WHOLESALE_CATEGORY = "Gabion Panels"


class GabionCutDemo(models.TransientModel):
    _name = "gabion.cut.demo"
    _description = "Gabion Cut Staging Demo Loader"

    # ------------------------------------------------------------------
    # Products and stock
    # ------------------------------------------------------------------
    @api.model
    def _company(self):
        return self.env["gabion.cut"]._target_company()

    @api.model
    def _category(self):
        category = self.env["product.category"].search(
            [("name", "=", WHOLESALE_CATEGORY)], limit=1
        )
        if not category:
            category = self.env["product.category"].create({
                "name": WHOLESALE_CATEGORY,
            })
        return category

    @api.model
    def _ensure_product(self, code, company, sale_ok=True):
        product = self.env["product.product"].search(
            [
                ("default_code", "=", code),
                "|",
                ("company_id", "=", company.id),
                ("company_id", "=", False),
            ],
            limit=1,
        )
        if product:
            return product
        parsed = parse_panel_code(code)
        if not parsed:
            raise UserError("Not a panel code: %s" % code)
        gauge, length, height = parsed
        name = "%smm %d x %dmm Gabion Panel" % (_gauge(gauge), length, height)
        template = self.env["product.template"].create({
            "name": name,
            "default_code": code,
            "type": "consu",
            "is_storable": True,
            "sale_ok": sale_ok,
            "purchase_ok": False,
            "list_price": 0.0,
            "standard_price": 0.0,
            "categ_id": self._category().id,
            "company_id": company.id,
        })
        product = template.product_variant_id
        if product.default_code != code:
            product.default_code = code
        return product

    @api.model
    def _set_quant(self, product, location, quantity):
        # Compare against on-hand, not available: a reserved quant is still
        # stock, and a loader rerun must not add the reserved amount back on
        # top of the stocktake count.
        quants = self.env["stock.quant"].search([
            ("product_id", "=", product.id),
            ("location_id", "=", location.id),
        ])
        current = sum(quants.mapped("quantity"))
        delta = quantity - current
        if abs(delta) > 1e-9:
            self.env["stock.quant"]._update_available_quantity(
                product, location, delta
            )

    # ------------------------------------------------------------------
    # Stocktake
    # ------------------------------------------------------------------
    @api.model
    def _load_stocktake(self, company, location):
        path = file_path("gabion_cut/data/au_stocktake_2026-10-29.csv")
        if not path:
            raise UserError("The AU stocktake CSV is missing from the module.")
        rows = 0
        codes = set()
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                code = (row.get("code") or "").strip()
                if not code:
                    continue
                quantity = float(row.get("qty") or 0)
                product = self._ensure_product(code, company)
                self._set_quant(product, location, quantity)
                codes.add(code)
                rows += 1
        return rows, codes

    # ------------------------------------------------------------------
    # Demo orders
    # ------------------------------------------------------------------
    @api.model
    def _customer(self, company):
        partner = self.env["res.partner"].search(
            [
                ("name", "=", "Gabion Cut Staging Demo"),
                "|",
                ("company_id", "=", company.id),
                ("company_id", "=", False),
            ],
            limit=1,
        )
        if not partner:
            partner = self.env["res.partner"].create({
                "name": "Gabion Cut Staging Demo",
                "company_id": company.id,
            })
        return partner

    @api.model
    def _demo_location(self, company):
        warehouse = self.env["gabion.cut"]._warehouse(company)
        location = self.env["stock.location"].search(
            [("name", "=", "GABION CUT DEMO"), ("company_id", "=", company.id)],
            limit=1,
        )
        if not location:
            location = self.env["stock.location"].create({
                "name": "GABION CUT DEMO",
                "usage": "internal",
                "company_id": company.id,
                "location_id": warehouse.view_location_id.id,
            })
        return location

    @api.model
    def _demo_carrier(self, company):
        """A zero-cost delivery method for the demo orders.

        Production installs `sale_shipping_guard`, which refuses to confirm a
        physical order with no carrier. The seed sets this one so the demo order
        confirms on a production-clone build (and on an empty build without the
        guard it is simply an unused delivery method).
        """
        if "delivery.carrier" not in self.env:
            return None
        carrier = self.env["delivery.carrier"].search(
            [
                ("name", "=", "Gabion Cut Demo"),
                "|",
                ("company_id", "=", company.id),
                ("company_id", "=", False),
            ],
            limit=1,
        )
        if carrier:
            return carrier
        product = self.env["product.product"].search(
            [("default_code", "=", "GAB-CUT-DELIVERY")], limit=1
        )
        if not product:
            product = self.env["product.product"].create({
                "name": "Gabion Cut Delivery",
                "default_code": "GAB-CUT-DELIVERY",
                "type": "service",
                "sale_ok": True,
                "purchase_ok": False,
                "list_price": 0.0,
            })
        return self.env["delivery.carrier"].create({
            "name": "Gabion Cut Demo",
            "delivery_type": "fixed",
            "fixed_price": 0.0,
            "product_id": product.id,
            "company_id": company.id,
        })

    @api.model
    def _sale_order(self, ref, lines, customer, company):
        order = self.env["sale.order"].search(
            [("client_order_ref", "=", ref), ("company_id", "=", company.id)],
            limit=1,
        )
        if not order:
            order = self.env["sale.order"].create({
                "partner_id": customer.id,
                "client_order_ref": ref,
                "company_id": company.id,
                "order_line": [(0, 0, {
                    "product_id": product.id,
                    "product_uom_qty": qty,
                }) for product, qty in lines],
            })
        # `sale_shipping_guard` refuses a physical order with no carrier.
        carrier = self._demo_carrier(company)
        if carrier and not order.carrier_id:
            order.carrier_id = carrier
        if order.state == "draft":
            order.action_confirm()
        # `sale_pick_on_payment` holds the delivery until the order is paid or
        # released by hand; a staging demo has no payment, so release it.
        if not order.picking_ids and hasattr(order, "_sale_pick_create_delivery"):
            order._sale_pick_create_delivery(manual=True)
        return order

    @api.model
    def _direct_pick(self, ref, product, qty, location, customer, company):
        warehouse = self.env["gabion.cut"]._warehouse(company)
        picking = self.env["stock.picking"].search(
            [("origin", "=", ref), ("company_id", "=", company.id)], limit=1
        )
        if picking:
            return picking
        customers = self.env.ref("stock.stock_location_customers")
        picking = self.env["stock.picking"].create({
            "picking_type_id": warehouse.out_type_id.id,
            "partner_id": customer.id,
            "company_id": company.id,
            "location_id": location.id,
            "location_dest_id": customers.id,
            "origin": ref,
            "move_ids": [(0, 0, {
                "origin": ref,
                "product_id": product.id,
                "product_uom_qty": qty,
                "product_uom": product.uom_id.id,
                "location_id": location.id,
                "location_dest_id": customers.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        return picking

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------
    @api.model
    def action_load(self):
        company = self._company()
        location = self.env["gabion.cut"]._default_location(company)
        customer = self._customer(company)

        rows, stocked_codes = self._load_stocktake(company, location)

        # The parts the cuts produce, and the offcut the cuts keep. The
        # stocktake holds the source panels; these start at zero.
        part_1800_375 = self._ensure_product("Gab4.5-1800-375", company)
        part_975_750 = self._ensure_product("Gab4.5-975-750", company)
        offcut_1050_750 = self._ensure_product("Gab4.5-1050-750", company)
        source_1800_900 = self._ensure_product("Gab4.5-1800-900", company)
        source_2100_750 = self._ensure_product("Gab4.5-2100-750", company)
        for product in (part_1800_375, part_975_750, offcut_1050_750):
            if product.default_code not in stocked_codes:
                self._set_quant(product, location, 0)

        # 10194: the two-up with no usable remainder.
        self._sale_order(
            "GAB-CUT-10194",
            [(part_1800_375, 2)],
            customer,
            company,
        )
        # The byproduct case: 2100 x 750 -> 1 x 975 x 750 + a kept 1050 x 750.
        self._sale_order(
            "GAB-CUT-OFFCUT",
            [(part_975_750, 1)],
            customer,
            company,
        )

        # Global-demand demo: one 2100 x 750 can leave a 1050 offcut that the
        # second pick cuts from. A second 1500 x 750 is the tempting
        # lower-waste source when the second pick is ignored.
        demo_location = self._demo_location(company)
        source_1500_750 = self._ensure_product("Gab4.5-1500-750", company)
        self._set_quant(source_2100_750, demo_location, 1)
        self._set_quant(source_1500_750, demo_location, 1)
        self._direct_pick(
            "GAB-CUT-DEMO-A", part_975_750, 1, demo_location, customer, company
        )
        self._direct_pick(
            "GAB-CUT-DEMO-B", part_975_750, 1, demo_location, customer, company
        )

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": "Gabion cut staging data loaded",
                "message": "%s stocktake rows set at %s; orders GAB-CUT-10194, "
                           "GAB-CUT-OFFCUT, GAB-CUT-DEMO-A/B ready."
                           % (rows, location.complete_name),
                "type": "success",
                "sticky": False,
            },
        }


def _gauge(value):
    value = float(value)
    if value.is_integer():
        return str(int(value))
    return "%g" % value
