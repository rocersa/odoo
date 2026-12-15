from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestDeliveryDispatch(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Company = cls.env["res.company"]
        cls.root_company = Company.create({
            "name": "Rocersa AU Shared Yard",
            "delivery_shared_yard": True,
        })
        cls.branch_a = Company.create({
            "name": "Corten AU Branch",
            "parent_id": cls.root_company.id,
        })
        cls.branch_b = Company.create({
            "name": "Gabion AU Branch",
            "parent_id": cls.root_company.id,
        })
        cls.unrelated_company = Company.create({"name": "Unrelated Company"})
        cls.env = cls.env(context=dict(
            cls.env.context,
            allowed_company_ids=[
                cls.root_company.id,
                cls.branch_a.id,
                cls.branch_b.id,
                cls.unrelated_company.id,
            ],
        ))
        cls.warehouse_a = cls._create_warehouse("AUC", cls.branch_a)
        cls.warehouse_b = cls._create_warehouse("AUG", cls.branch_b)
        cls.warehouse_unrelated = cls._create_warehouse(
            "UNR", cls.unrelated_company
        )
        cls.customer = cls.env["res.partner"].create({"name": "Delivery Customer"})
        cls.customer_location = cls.env.ref("stock.stock_location_customers")
        cls.product = cls.env["product.product"].create({
            "name": "Yard Panel",
            "type": "consu",
            "is_storable": True,
            "weight": 10.0,
            "volume": 0.5,
            "company_id": False,
        })
        cls.product_unstocked = cls.env["product.product"].create({
            "name": "Unstocked Panel",
            "type": "consu",
            "is_storable": True,
            "company_id": False,
        })
        cls.delivery_product = cls.env["product.product"].create({
            "name": "Delivery Service",
            "type": "service",
            "sale_ok": False,
            "purchase_ok": False,
            "company_id": False,
        })
        cls.carrier_internal = cls._create_carrier("Internal Delivery", True)
        cls.carrier_external = cls._create_carrier("External Couriers", False)
        cls.carrier_collect = cls._create_carrier("Collect", False)
        cls.carrier_packing = cls._create_carrier(
            "Packing and strapping fee", False
        )
        for warehouse in (
            cls.warehouse_a,
            cls.warehouse_b,
            cls.warehouse_unrelated,
        ):
            cls.env["stock.quant"]._update_available_quantity(
                cls.product, warehouse.lot_stock_id, 100.0
            )

    @classmethod
    def _create_warehouse(cls, code, company):
        warehouse = cls.env["stock.warehouse"].create({
            "name": f"{code} Warehouse",
            "code": code,
            "company_id": company.id,
        })
        (warehouse.in_type_id | warehouse.out_type_id).write({
            "auto_batch": False,
            "batch_group_by_partner": False,
        })
        return warehouse

    @classmethod
    def _create_carrier(cls, name, internal):
        return cls.env["delivery.carrier"].create({
            "name": name,
            "delivery_type": "fixed",
            "product_id": cls.delivery_product.id,
            "is_internal_delivery": internal,
        })

    def _make_picking(
        self,
        company,
        warehouse,
        carrier=None,
        ref="REF",
        qty=1.0,
        confirm=True,
        assign=True,
        picking_type=None,
        location_dest=None,
        product=None,
    ):
        product = product or self.product
        picking_type = picking_type or warehouse.out_type_id
        location_dest = location_dest or self.customer_location
        picking = self.env["stock.picking"].create({
            "picking_type_id": picking_type.id,
            "company_id": company.id,
            "partner_id": self.customer.id,
            "location_id": warehouse.lot_stock_id.id,
            "location_dest_id": location_dest.id,
            "origin": ref,
            "carrier_id": carrier.id if carrier else False,
            "move_ids": [Command.create({
                "product_id": product.id,
                "product_uom_qty": qty,
                "product_uom": product.uom_id.id,
                "location_id": warehouse.lot_stock_id.id,
                "location_dest_id": location_dest.id,
                "company_id": company.id,
            })],
        })
        if confirm:
            picking.action_confirm()
        if assign:
            picking.action_assign()
        return picking

    def _mark_picked(self, pickings):
        for picking in pickings:
            for move in picking.move_ids:
                move.write({
                    "quantity": move.product_uom_qty,
                    "picked": True,
                })

    def _quant_quantity(self, product, location):
        quants = self.env["stock.quant"]._gather(product, location)
        return sum(quants.mapped("quantity"))

    def test_shared_yard_company_tree_and_user_access(self):
        self.assertTrue(self.root_company.delivery_shared_yard)
        self.assertFalse(self.branch_a.delivery_shared_yard)
        shared = self.env["res.company"]._get_delivery_shared_company_ids()
        self.assertTrue(
            {self.root_company.id, self.branch_a.id, self.branch_b.id}
            <= set(shared.ids)
        )
        self.assertNotIn(self.unrelated_company.id, shared.ids)
        tree = self.env[
            "res.company"
        ]._get_delivery_shared_company_tree_ids(self.branch_a)
        self.assertEqual(
            set(tree.ids),
            {self.root_company.id, self.branch_a.id, self.branch_b.id},
        )
        self.assertTrue(
            self.env["res.company"]._delivery_company_is_in_shared_yard(
                self.branch_a
            )
        )
        self.assertFalse(
            self.env["res.company"]._delivery_company_is_in_shared_yard(
                self.unrelated_company
            )
        )
        limited_user = new_test_user(
            self.env,
            login="dispatch-limited-user",
            groups="base.group_user,stock.group_stock_user",
            company_id=self.root_company.id,
            company_ids=[Command.set(
                [self.root_company.id, self.branch_a.id]
            )],
        )
        limited_shared = self.env[
            "res.company"
        ].with_user(limited_user)._get_delivery_shared_company_ids()
        self.assertEqual(
            set(limited_shared.ids),
            {self.root_company.id, self.branch_a.id},
        )
        self.assertNotIn(self.branch_b.id, limited_shared.ids)

    def test_carrier_flag_and_pending_domain_filters(self):
        self.assertTrue(self.carrier_internal.is_internal_delivery)
        self.assertFalse(self.carrier_external.is_internal_delivery)
        self.assertFalse(self.carrier_collect.is_internal_delivery)
        self.assertFalse(self.carrier_packing.is_internal_delivery)
        internal = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="INT-1",
        )
        external = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_external,
            ref="EXT-1",
        )
        collect = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_collect,
            ref="COL-1",
        )
        packing = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_packing,
            ref="PKG-1",
        )
        self.assertTrue(internal.is_internal_delivery)
        self.assertTrue(internal.delivery_pending)
        for picking in external | collect | packing:
            self.assertFalse(picking.is_internal_delivery)
            self.assertFalse(picking.delivery_pending)
        pending = self.env["stock.picking"].search([
            ("delivery_pending", "=", True)
        ])
        self.assertIn(internal, pending)
        self.assertNotIn(external, pending)
        self.assertNotIn(collect, pending)
        self.assertNotIn(packing, pending)
        internal_filter = self.env["stock.picking"].search([
            ("is_internal_delivery", "=", True)
        ])
        self.assertIn(internal, internal_filter)
        self.assertNotIn(external, internal_filter)
        external.write({"carrier_id": self.carrier_internal.id})
        self.assertTrue(external.is_internal_delivery)
        self.assertTrue(external.delivery_pending)
        self.assertIn(
            external,
            self.env["stock.picking"].search([
                ("delivery_pending", "=", True)
            ]),
        )
        external.write({"carrier_id": self.carrier_collect.id})
        self.assertFalse(external.is_internal_delivery)
        self.assertFalse(external.delivery_pending)

    def test_pending_excludes_non_ready_non_outgoing_and_batched(self):
        ready = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="READY-1",
        )
        self.assertEqual(ready.state, "assigned")
        self.assertTrue(ready.delivery_pending)
        draft = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="DRAFT-1",
            confirm=False,
            assign=False,
        )
        self.assertEqual(draft.state, "draft")
        self.assertFalse(draft.delivery_pending)
        waiting = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="WAIT-1",
            qty=1.0,
            product=self.product_unstocked,
        )
        self.assertNotEqual(waiting.state, "assigned")
        self.assertFalse(waiting.delivery_pending)
        done = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="DONE-1",
        )
        self._mark_picked(done)
        done.button_validate()
        self.assertEqual(done.state, "done")
        self.assertFalse(done.delivery_pending)
        cancelled = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="CANCEL-1",
        )
        cancelled.action_cancel()
        self.assertEqual(cancelled.state, "cancel")
        self.assertFalse(cancelled.delivery_pending)
        internal_dest = self.env["stock.location"].create({
            "name": "Quarantine Bay",
            "usage": "internal",
            "location_id": self.warehouse_a.view_location_id.id,
            "company_id": self.branch_a.id,
        })
        internal_pick = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="INTERNAL-1",
            picking_type=self.warehouse_a.int_type_id,
            location_dest=internal_dest,
        )
        self.assertFalse(internal_pick.is_internal_delivery)
        self.assertFalse(internal_pick.delivery_pending)
        batched = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="BATCHED-1",
        )
        batch = self.env["stock.picking.batch"].create({
            "company_id": self.root_company.id,
            "picking_ids": [Command.link(batched.id)],
        })
        self.assertEqual(batched.batch_id, batch)
        self.assertFalse(batched.delivery_pending)
        pending = self.env["stock.picking"].search([
            ("delivery_pending", "=", True)
        ])
        self.assertIn(ready, pending)
        for picking in draft | waiting | done | cancelled | internal_pick | batched:
            self.assertNotIn(picking, pending)

    def test_shared_yard_mixed_batch_sanity_and_unrelated_rejection(self):
        pick_a = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="MIX-A",
        )
        pick_b = self._make_picking(
            self.branch_b,
            self.warehouse_b,
            self.carrier_internal,
            ref="MIX-B",
        )
        pick_unrelated = self._make_picking(
            self.unrelated_company,
            self.warehouse_unrelated,
            self.carrier_internal,
            ref="MIX-UNRELATED",
        )
        batch = self.env["stock.picking.batch"].create({
            "company_id": self.root_company.id,
            "picking_ids": [
                Command.link(pick_a.id),
                Command.link(pick_b.id),
            ],
        })
        self.assertEqual(batch.company_id, self.root_company)
        self.assertTrue(batch.is_shared_yard_run)
        self.assertTrue(batch.is_mixed_run)
        self.assertFalse(batch.picking_type_id)
        self.assertTrue(batch.has_dispatch_management)
        self.assertIn(pick_a, batch.allowed_picking_ids)
        self.assertIn(pick_b, batch.allowed_picking_ids)
        self.assertNotIn(pick_unrelated, batch.allowed_picking_ids)
        batch._sanity_check()
        with self.assertRaises(UserError):
            batch.write({"picking_ids": [Command.link(pick_unrelated.id)]})
        with self.assertRaises(UserError):
            self.env["stock.picking.batch"].create({
                "company_id": self.root_company.id,
                "picking_ids": [Command.link(pick_unrelated.id)],
            })

    def test_mixed_batch_confirm_and_done_per_company(self):
        qty_a = 2.0
        qty_b = 3.0
        pick_a = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="VAL-A",
            qty=qty_a,
        )
        pick_b = self._make_picking(
            self.branch_b,
            self.warehouse_b,
            self.carrier_internal,
            ref="VAL-B",
            qty=qty_b,
        )
        before_a = self._quant_quantity(
            self.product, self.warehouse_a.lot_stock_id
        )
        before_b = self._quant_quantity(
            self.product, self.warehouse_b.lot_stock_id
        )
        batch = self.env["stock.picking.batch"].create({
            "company_id": self.root_company.id,
            "picking_ids": [
                Command.link(pick_a.id),
                Command.link(pick_b.id),
            ],
        })
        batch.action_confirm()
        self.assertEqual(batch.state, "in_progress")
        self._mark_picked(pick_a | pick_b)
        result = batch.action_done()
        self.assertIs(result, True)
        self.assertEqual(pick_a.state, "done")
        self.assertEqual(pick_b.state, "done")
        self.assertEqual(batch.state, "done")
        self.assertEqual(pick_a.batch_id, batch)
        self.assertEqual(pick_b.batch_id, batch)
        self.assertTrue(all(m.state == "done" for m in pick_a.move_ids))
        self.assertTrue(all(m.state == "done" for m in pick_b.move_ids))
        self.assertAlmostEqual(
            self._quant_quantity(self.product, self.warehouse_a.lot_stock_id),
            before_a - qty_a,
        )
        self.assertAlmostEqual(
            self._quant_quantity(self.product, self.warehouse_b.lot_stock_id),
            before_b - qty_b,
        )
        quant_a = self.env["stock.quant"]._gather(
            self.product, self.warehouse_a.lot_stock_id
        )
        quant_b = self.env["stock.quant"]._gather(
            self.product, self.warehouse_b.lot_stock_id
        )
        self.assertEqual(set(quant_a.mapped("company_id").ids), {self.branch_a.id})
        self.assertEqual(set(quant_b.mapped("company_id").ids), {self.branch_b.id})

    def test_shared_run_sequence_and_native_batch_sequence(self):
        run_one = self.env["stock.picking.batch"].create({
            "company_id": self.root_company.id,
        })
        run_two = self.env["stock.picking.batch"].create({
            "company_id": self.root_company.id,
        })
        self.assertRegex(run_one.name, r"^RUN/\d{2}/\d{4}$")
        self.assertRegex(run_two.name, r"^RUN/\d{2}/\d{4}$")
        self.assertNotEqual(run_one.name, run_two.name)
        native = self.env["stock.picking.batch"].create({
            "company_id": self.unrelated_company.id,
            "picking_type_id": self.warehouse_unrelated.out_type_id.id,
        })
        self.assertTrue(native.name.startswith("BATCH/"))
        self.assertFalse(native.name.startswith("RUN/"))

    def test_single_company_standard_batch_regression(self):
        pick_a = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="STD-A",
        )
        pick_b = self._make_picking(
            self.branch_b,
            self.warehouse_b,
            self.carrier_internal,
            ref="STD-B",
        )
        standard = self.env["stock.picking.batch"].create({
            "company_id": self.branch_a.id,
            "picking_type_id": self.warehouse_a.out_type_id.id,
            "picking_ids": [Command.link(pick_a.id)],
        })
        self.assertFalse(standard.is_shared_yard_run)
        self.assertFalse(standard.is_mixed_run)
        self.assertEqual(standard.picking_ids, pick_a)
        standard._sanity_check()
        standard.action_confirm()
        self.assertEqual(standard.state, "in_progress")
        with self.assertRaises(UserError):
            standard.write({"picking_ids": [Command.link(pick_b.id)]})
        with self.assertRaises(UserError):
            self.env["stock.picking.batch"].create({
                "company_id": self.branch_a.id,
                "picking_type_id": self.warehouse_a.out_type_id.id,
                "picking_ids": [
                    Command.link(pick_a.id),
                    Command.link(pick_b.id),
                ],
            })

    def test_action_create_delivery_run_from_pending(self):
        pick_a = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="RUN-A",
        )
        pick_b = self._make_picking(
            self.branch_b,
            self.warehouse_b,
            self.carrier_internal,
            ref="RUN-B",
        )
        action = (pick_a | pick_b).action_create_delivery_run()
        self.assertEqual(action["res_model"], "stock.picking.batch")
        batch = self.env["stock.picking.batch"].browse(action["res_id"])
        self.assertEqual(batch.company_id, self.root_company)
        self.assertEqual(set(batch.picking_ids.ids), {pick_a.id, pick_b.id})
        self.assertTrue(batch.name.startswith("RUN/"))
        self.assertFalse(pick_a.delivery_pending)
        self.assertFalse(pick_b.delivery_pending)
        self.assertFalse(batch.picking_type_id)

    def test_access_rules_shared_batch_and_missing_branch(self):
        dispatcher_all = new_test_user(
            self.env,
            login="dispatch-all-branches",
            groups="base.group_user,stock.group_stock_user",
            company_id=self.root_company.id,
            company_ids=[Command.set([
                self.root_company.id,
                self.branch_a.id,
                self.branch_b.id,
            ])],
        )
        dispatcher_partial = new_test_user(
            self.env,
            login="dispatch-missing-branch",
            groups="base.group_user,stock.group_stock_user",
            company_id=self.root_company.id,
            company_ids=[Command.set([
                self.root_company.id,
                self.branch_a.id,
            ])],
        )
        unrelated_user = new_test_user(
            self.env,
            login="dispatch-unrelated",
            groups="base.group_user,stock.group_stock_user",
            company_id=self.unrelated_company.id,
            company_ids=[Command.set([self.unrelated_company.id])],
        )
        pick_a = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="ACC-A",
        )
        pick_b = self._make_picking(
            self.branch_b,
            self.warehouse_b,
            self.carrier_internal,
            ref="ACC-B",
        )
        all_context = {"allowed_company_ids": [
            self.root_company.id,
            self.branch_a.id,
            self.branch_b.id,
        ]}
        pending_all = self.env["stock.picking"].with_user(
            dispatcher_all
        ).with_context(**all_context).search([
            ("delivery_pending", "=", True)
        ])
        self.assertIn(pick_a, pending_all)
        self.assertIn(pick_b, pending_all)
        partial_context = {"allowed_company_ids": [
            self.root_company.id,
            self.branch_a.id,
        ]}
        pending_partial = self.env["stock.picking"].with_user(
            dispatcher_partial
        ).with_context(**partial_context).search([
            ("delivery_pending", "=", True)
        ])
        self.assertIn(pick_a, pending_partial)
        self.assertNotIn(pick_b, pending_partial)
        unrelated_pending = self.env["stock.picking"].with_user(
            unrelated_user
        ).with_context(allowed_company_ids=[self.unrelated_company.id]).search([
            ("delivery_pending", "=", True)
        ])
        self.assertNotIn(pick_a, unrelated_pending)
        self.assertNotIn(pick_b, unrelated_pending)
        batch = self.env["stock.picking.batch"].create({
            "company_id": self.root_company.id,
            "picking_ids": [
                Command.link(pick_a.id),
                Command.link(pick_b.id),
            ],
        })
        run_all = self.env["stock.picking.batch"].with_user(
            dispatcher_all
        ).with_context(**all_context).search([("id", "=", batch.id)])
        self.assertEqual(run_all.ids, batch.ids)
        partial_run = self.env["stock.picking.batch"].with_user(
            dispatcher_partial
        ).with_context(**partial_context).search([("id", "=", batch.id)])
        self.assertFalse(partial_run)
        partial_batch = self.env["stock.picking.batch"].with_user(
            dispatcher_partial
        ).with_context(**partial_context).browse(batch.id)
        with self.assertRaises(AccessError):
            partial_batch.action_done()
        unrelated_run = self.env["stock.picking.batch"].with_user(
            unrelated_user
        ).with_context(allowed_company_ids=[self.unrelated_company.id]).search([
            ("id", "=", batch.id)
        ])
        self.assertFalse(unrelated_run)

    def test_pending_action_views_and_map(self):
        pending_action = self.env.ref(
            "rocersa_delivery_dispatch.action_delivery_pending"
        )
        run_action = self.env.ref("rocersa_delivery_dispatch.action_delivery_run")
        self.assertEqual(pending_action.res_model, "stock.picking")
        self.assertIn("delivery_pending", pending_action.domain or "")
        self.assertEqual(run_action.res_model, "stock.picking.batch")
        self.assertTrue(
            self.env.ref("rocersa_delivery_dispatch.menu_delivery_pending")
        )
        self.assertTrue(
            self.env.ref("rocersa_delivery_dispatch.menu_delivery_runs")
        )
        pending_list = self.env.ref(
            "rocersa_delivery_dispatch.view_delivery_picking_pending_list"
        )
        pending_kanban = self.env.ref(
            "rocersa_delivery_dispatch.view_delivery_picking_pending_kanban"
        )
        list_view = self.env["stock.picking"].get_view(pending_list.id, "list")
        self.assertIn("delivery_pending", list_view["arch"])
        kanban_view = self.env["stock.picking"].get_view(
            pending_kanban.id, "kanban"
        )
        self.assertIn("partner_id", kanban_view["arch"])
        batch_form = self.env["stock.picking.batch"].get_view(False, "form")
        self.assertIn("vehicle_id", batch_form["arch"])
        self.assertIn("driver_id", batch_form["arch"])
        self.assertIn("run_company_id", batch_form["arch"])
        self.assertIn("action_picking_map_view", batch_form["arch"])
        gantt_view = self.env["stock.picking.batch"].get_view(
            self.env.ref(
                "stock_fleet_enterprise.view_stock_picking_batch_gantt"
            ).id,
            "gantt",
        )
        self.assertIn("gantt", gantt_view["arch"])
        pick_a = self._make_picking(
            self.branch_a,
            self.warehouse_a,
            self.carrier_internal,
            ref="MAP-A",
        )
        batch = self.env["stock.picking.batch"].create({
            "company_id": self.root_company.id,
            "picking_ids": [Command.link(pick_a.id)],
        })
        batch.company_id.partner_id.write({
            "partner_latitude": -33.6678263,
            "partner_longitude": 150.8606924,
        })
        map_action = batch.action_picking_map_view()
        self.assertEqual(map_action["res_model"], "stock.picking")
        self.assertIn(("id", "in", [pick_a.id]), map_action["domain"])
        self.assertEqual(
            map_action["context"]["delivery_yard_lat"], -33.6678263
        )
        self.assertEqual(
            map_action["context"]["delivery_yard_lng"], 150.8606924
        )
        map_view = self.env.ref(
            "rocersa_delivery_dispatch.view_delivery_picking_map"
        )
        self.assertIn("rocersa_delivery_route_map", map_view.arch)
