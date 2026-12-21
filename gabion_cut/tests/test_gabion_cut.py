# -*- coding: utf-8 -*-

from odoo.tests import TransactionCase, tagged

from ..models.cut_utils import (
    offcut_code,
    parse_panel_code,
    pieces_along,
    yield_options,
)


@tagged("post_install", "-at_install")
class TestGabionCut(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create({
            "name": "Gabion Cut Test Co",
            "gabion_cut_enabled": True,
        })
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        if not cls.warehouse:
            cls.warehouse = cls.env["stock.warehouse"].create({
                "name": "Gabion Cut Test WH",
                "code": "GCT",
                "company_id": cls.company.id,
            })
        cls.location = cls.warehouse.lot_stock_id
        cls.customers = cls.env.ref("stock.stock_location_customers")
        cls.partner = cls.env["res.partner"].create({
            "name": "Gabion Cut Test Customer",
            "company_id": cls.company.id,
        })
        cls.planner = cls.env["gabion.cut"]

        cls.source_1800_900 = cls._product("Gab4.5-1800-900")
        cls.source_2100_750 = cls._product("Gab4.5-2100-750")
        cls.source_1500_750 = cls._product("Gab4.5-1500-750")
        cls.part_1800_375 = cls._product("Gab4.5-1800-375")
        cls.part_975_750 = cls._product("Gab4.5-975-750")
        cls.offcut_1050_750 = cls._product("Gab4.5-1050-750")

    @classmethod
    def _product(cls, code):
        template = cls.env["product.template"].create({
            "name": code,
            "default_code": code,
            "type": "consu",
            "is_storable": True,
            "sale_ok": True,
            "company_id": cls.company.id,
        })
        product = template.product_variant_id
        if product.default_code != code:
            product.default_code = code
        return product

    def _stock(self, product, qty, location=None):
        self.env["stock.quant"]._update_available_quantity(
            product, location or self.location, qty
        )

    def _pick(self, ref, product, qty, location=None):
        location = location or self.location
        picking = self.env["stock.picking"].create({
            "picking_type_id": self.warehouse.out_type_id.id,
            "partner_id": self.partner.id,
            "company_id": self.company.id,
            "location_id": location.id,
            "location_dest_id": self.customers.id,
            "origin": ref,
            "move_ids": [(0, 0, {
                "origin": ref,
                "product_id": product.id,
                "product_uom_qty": qty,
                "product_uom": product.uom_id.id,
                "location_id": location.id,
                "location_dest_id": self.customers.id,
            })],
        })
        picking.action_confirm()
        picking.action_assign()
        return picking

    # ------------------------------------------------------------------
    # Pure helpers
    # ------------------------------------------------------------------
    def test_parse_panel_code(self):
        self.assertEqual(parse_panel_code("Gab4.5-1800-900"), (4.5, 1800, 900))
        self.assertIsNone(parse_panel_code("Gabion Panel"))
        self.assertIsNone(parse_panel_code(""))

    def test_pieces_and_offcut(self):
        self.assertEqual(pieces_along(2100, 975), (2, 0))
        self.assertEqual(pieces_along(2100, 975)[0], 2)
        options = yield_options((2100, 750), (975, 750), cover=1)
        remainders = {option["pieces"]: option["remainder"] for option in options}
        self.assertEqual(remainders[1], 1050)
        self.assertEqual(remainders[2], 0)
        self.assertEqual(offcut_code((1050, 750), 4.5), "Gab4.5-1050-750")

    # ------------------------------------------------------------------
    # Planning
    # ------------------------------------------------------------------
    def test_two_up_from_one_source_with_no_offcut(self):
        self._stock(self.source_1800_900, 1)
        picking = self._pick("GAB-CUT-10194", self.part_1800_375, 2)
        plan = self.planner._plan(picking, self.company, location=self.location)
        cut_lines = [line for line in plan["lines"] if line["source_id"]]
        self.assertTrue(plan["available"])
        self.assertEqual(len(cut_lines), 1)
        line = cut_lines[0]
        self.assertEqual(line["source_id"], self.source_1800_900.id)
        self.assertEqual(line["source_qty"], 1)
        self.assertEqual(line["qty_to_cut"], 2)
        self.assertFalse(line["offcut_id"])

    def test_cut_keeps_the_remainder_as_an_offcut(self):
        self._stock(self.source_2100_750, 1)
        picking = self._pick("GAB-CUT-OFFCUT", self.part_975_750, 1)
        plan = self.planner._plan(picking, self.company, location=self.location)
        line = [line for line in plan["lines"] if line["source_id"]][0]
        self.assertEqual(line["source_id"], self.source_2100_750.id)
        self.assertEqual(line["offcut_id"], self.offcut_1050_750.id)
        self.assertEqual(line["offcut_qty"], 1)

    def test_global_demand_bias_plans_two_picks_together(self):
        self._stock(self.source_2100_750, 1)
        self._stock(self.source_1500_750, 1)
        pick_a = self._pick("GAB-CUT-DEMO-A", self.part_975_750, 1)
        pick_b = self._pick("GAB-CUT-DEMO-B", self.part_975_750, 1)
        plan = self.planner._plan(
            pick_a | pick_b, self.company, location=self.location
        )
        lines = {line["picking_id"]: line for line in plan["lines"] if line["source_id"]}
        self.assertIn(pick_a.id, lines)
        self.assertIn(pick_b.id, lines)
        # A takes the 2100 so the 1050 offcut can serve B; the lower-waste 1500
        # is only attractive when B is ignored.
        self.assertEqual(lines[pick_a.id]["source_id"], self.source_2100_750.id)
        self.assertEqual(lines[pick_a.id]["offcut_id"], self.offcut_1050_750.id)
        self.assertEqual(lines[pick_b.id]["source_id"], self.offcut_1050_750.id)
        self.assertTrue(plan["available"])

    # ------------------------------------------------------------------
    # MO writer
    # ------------------------------------------------------------------
    def test_create_cut_order_links_the_delivery(self):
        self._stock(self.source_1800_900, 1)
        picking = self._pick("GAB-CUT-10194-MO", self.part_1800_375, 2)
        plan = self.planner._plan(picking, self.company, location=self.location)
        mo = self.planner.create_from_plan(plan["lines"])
        self.assertEqual(len(mo), 1)
        self.assertEqual(mo.origin, "GAB-CUT-10194-MO")
        self.assertEqual(mo.state, "confirmed")
        self.assertEqual(mo.move_raw_ids.product_id, self.source_1800_900)
        self.assertEqual(mo.move_raw_ids.product_uom_qty, 1)
        self.assertEqual(mo.move_finished_ids.product_id, self.part_1800_375)
        self.assertEqual(mo.move_finished_ids.product_uom_qty, 2)
        self.assertEqual(len(mo.workorder_ids), 1)
        self.assertEqual(mo.workorder_ids.mapped("name"), ["Cut"])
        self.assertEqual(len(mo.cut_line_ids), 1)
        self.assertEqual(mo.cut_line_ids.source_id, self.source_1800_900)
        self.assertEqual(mo.cut_line_ids.output_id, self.part_1800_375)
        self.assertEqual(mo.gabion_pick_id, picking)
        self.assertEqual(mo.cut_line_ids.picking_id, picking)
        self.assertIn("1800-900", mo.cut_line_ids.pattern)
        self.assertIn(picking.name, mo.cut_line_ids.pattern)
        delivery_move = picking.move_ids.filtered(
            lambda move: move.product_id == self.part_1800_375
        )
        self.assertIn(mo.move_finished_ids, delivery_move.move_orig_ids)
        self.assertGreater(sum(mo.workorder_ids.mapped("duration_expected")), 0)

    # ------------------------------------------------------------------
    # Operation sheet source locations
    # ------------------------------------------------------------------
    def _bay(self, name):
        return self.env["stock.location"].create({
            "name": name,
            "usage": "internal",
            "location_id": self.location.id,
            "company_id": self.company.id,
        })

    def test_operation_sheet_shows_fetch_location(self):
        bay = self._bay("Bay 1G")
        self._stock(self.part_1800_375, 2, location=bay)
        picking = self._pick("GAB-SHEET-LOC", self.part_1800_375, 2)
        sheet = picking.gabion_operation_sheet
        self.assertIn("2     x Gab4.5-1800-375 [Bay 1G]", sheet)

    def test_operation_sheet_shows_cut_source_location(self):
        self.company.gabion_cut_enabled = True
        bay = self._bay("Bay 2E")
        self._stock(self.source_1800_900, 1, location=bay)
        picking = self._pick("GAB-SHEET-CUT", self.part_1800_375, 2)
        plan = self.planner._plan(picking, self.company, location=self.location)
        self.planner.create_from_plan(plan["lines"])
        sheet = picking.gabion_operation_sheet
        self.assertIn("1     x Gab4.5-1800-900 [Bay 2E]   (cut source)", sheet)

    def test_offcut_stock_only_lists_locations_under_stock(self):
        self.company.gabion_cut_enabled = True
        stock_bay = self._bay("Bay 1B")
        output = self.env["stock.location"].create({
            "name": "Output",
            "usage": "internal",
            "location_id": self.warehouse.view_location_id.id,
            "company_id": self.company.id,
        })
        cage = self.env["stock.location"].create({
            "name": "Cage",
            "usage": "internal",
            "location_id": output.id,
            "company_id": self.company.id,
        })
        self._stock(self.source_2100_750, 1)
        picking = self._pick("GAB-OFFCUT-LOC", self.part_975_750, 1)
        plan = self.planner._plan(picking, self.company, location=self.location)
        mo = self.planner.create_from_plan(plan["lines"])
        line = mo.cut_line_ids.filtered("offcut_id")[:1]
        self.assertEqual(line.offcut_id, self.offcut_1050_750)
        self._stock(self.offcut_1050_750, 16, location=stock_bay)
        self._stock(self.offcut_1050_750, 16, location=cage)
        line.invalidate_recordset(["offcut_stock"])
        self.assertEqual(
            line.offcut_stock, "%s (16)" % stock_bay.complete_name
        )
        self.assertNotIn("Cage", line.offcut_stock)

    # ------------------------------------------------------------------
    # Collect order location
    # ------------------------------------------------------------------
    def _quant_qty(self, product, location):
        quants = self.env["stock.quant"].search([
            ("product_id", "=", product.id),
            ("location_id", "=", location.id),
        ])
        return (
            sum(quants.mapped("quantity")),
            sum(quants.mapped("reserved_quantity")),
        )

    def test_delivery_order_moves_as_a_whole_to_a_location(self):
        self.company.gabion_cut_enabled = True
        output = self.env["stock.location"].create({
            "name": "Test Output",
            "usage": "internal",
            "location_id": self.warehouse.view_location_id.id,
            "company_id": self.company.id,
        })
        cage = self.env["stock.location"].create({
            "name": "Cage",
            "usage": "internal",
            "location_id": output.id,
            "company_id": self.company.id,
        })
        self._stock(self.part_1800_375, 1, location=output)
        picking = self._pick("GAB-COLLECT", self.part_1800_375, 1, location=output)
        self.assertEqual(picking.state, "assigned")
        self.assertTrue(picking.gabion_store_available)

        picking._gabion_store_order_at(cage)

        # The delivery keeps the output as its source and stays ready; only the
        # stock and the move lines move down into the bay.
        self.assertEqual(picking.location_id, output)
        self.assertEqual(picking.move_ids.location_id, output)
        self.assertEqual(picking.move_line_ids.location_id, cage)
        self.assertEqual(picking.gabion_store_location_id, cage)
        self.assertEqual(picking.gabion_store_badge, "In Cage")
        self.assertEqual(picking.state, "assigned")
        self.assertEqual(self._quant_qty(self.part_1800_375, output), (0.0, 0.0))
        self.assertEqual(self._quant_qty(self.part_1800_375, cage), (1.0, 1.0))

        self.env["gabion.cut.operation"]._validate_picking(picking)
        self.assertEqual(picking.state, "done")
        self.assertFalse(picking.gabion_store_badge)
        self.assertEqual(self._quant_qty(self.part_1800_375, cage), (0.0, 0.0))
