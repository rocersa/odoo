# -*- coding: utf-8 -*-

from odoo import api, fields, models

AU_GROUPS = [
    ("au_receipt", "AU Receipt"),
    ("au_pick", "AU Pick"),
    ("au_delivery", "AU Delivery"),
    ("au_collect", "AU Collect"),
]

# The Australia yard is served by these two warehouses (Gabion1 AU, Corten AU);
# match on the warehouse code, not the company name ("Gabion1 AU" has no
# "Australia" in it).
AU_WAREHOUSE_CODES = ("AUG", "AUC")

# Count domains from stock._compute_picking_count; repeated so a grouped card
# can sum its sibling operation types across the AU companies.
COUNT_DOMAINS = {
    "count_picking_draft": [("state", "=", "draft")],
    "count_picking_waiting": [("state", "in", ("confirmed", "waiting"))],
    "count_picking_ready": [("state", "=", "assigned")],
    "count_picking": [("state", "in", ("assigned", "waiting", "confirmed"))],
    "count_picking_late": [
        ("state", "in", ("assigned", "waiting", "confirmed")),
        "|", ("scheduled_date", "<", fields.Date.today()),
        ("has_deadline_issue", "=", True),
    ],
    "count_picking_backorders": [
        ("backorder_id", "!=", False),
        ("state", "in", ("confirmed", "assigned", "waiting")),
    ],
}


class StockPickingType(models.Model):
    _inherit = "stock.picking.type"

    gabion_hide_overview = fields.Boolean(
        string="Hide from Overview",
        compute="_compute_gabion_hide_overview",
        store=True,
        help="Hide this operation from the Inventory overview. It is an internal "
             "manufacturing step (or the Corten manufacturing type); staff should "
             "not run it directly, but it stays available for debugging.",
    )
    au_overview_group = fields.Selection(
        AU_GROUPS,
        string="AU Overview Group",
        help="Merge this operation into an AU yard card aggregating both "
             "Australian companies, instead of its own card.",
    )
    au_overview_lead = fields.Boolean(
        string="AU Overview Lead",
        help="The one operation in an AU group that renders as the combined card.",
    )
    au_overview_label = fields.Char(
        compute="_compute_au_overview_label",
        string="AU Overview Label",
    )

    @api.depends("name", "au_overview_group")
    def _compute_au_overview_label(self):
        labels = dict(self._fields["au_overview_group"].selection)
        for picking_type in self:
            picking_type.au_overview_label = (
                labels.get(picking_type.au_overview_group) or picking_type.name
            )

    @api.depends("code", "warehouse_id")
    def _compute_gabion_hide_overview(self):
        Warehouse = self.env["stock.warehouse"].sudo()
        gabion = Warehouse.search([("company_id.name", "=like", "Gabion%")])
        corten = Warehouse.search([
            "|",
            ("company_id.name", "ilike", "corten"),
            ("company_id.name", "ilike", "cor-ten"),
        ])
        hidden = (
            gabion.pbm_type_id
            | gabion.manu_type_id
            | gabion.sam_type_id
            | corten.manu_type_id
        ).ids
        for picking_type in self:
            picking_type.gabion_hide_overview = picking_type.id in hidden

    # ------------------------------------------------------------------
    # AU aggregation
    # ------------------------------------------------------------------
    def _au_sibling_ids(self):
        """The operation types whose counts this record represents.

        A grouped AU operation stands for every type in its group the user may
        see (record rules keep it to their allowed companies), so counts and
        lists are combined across the AU companies.
        """
        self.ensure_one()
        if not self.au_overview_group:
            return self.ids
        return self.search([
            ("au_overview_group", "=", self.au_overview_group),
        ]).ids

    def _au_picking_domain(self):
        """The `stock.picking` domain a grouped card represents.

        Pick/receipt groups are by operation type. Collect and Delivery cannot
        be: Corten books collect orders on its Delivery type with the Collect
        carrier, so collect is 'a collect type OR a delivery type with the
        Collect carrier' and delivery is 'a delivery type without that carrier'.
        """
        self.ensure_one()
        group = self.au_overview_group
        if not group:
            return [("picking_type_id", "in", self.ids)]
        if group not in ("au_collect", "au_delivery"):
            return [("picking_type_id", "in", self._au_sibling_ids())]

        PickingType = self.env["stock.picking.type"]
        collect_types = PickingType.search([("au_overview_group", "=", "au_collect")])
        delivery_types = PickingType.search([("au_overview_group", "=", "au_delivery")])
        collect_carriers = self.env["delivery.carrier"].sudo().search([
            ("name", "ilike", "collect"),
        ])
        if group == "au_collect":
            return [
                "|",
                ("picking_type_id", "in", collect_types.ids),
                "&", ("picking_type_id", "in", delivery_types.ids),
                     ("carrier_id", "in", collect_carriers.ids),
            ]
        return [
            ("picking_type_id", "in", delivery_types.ids),
            "|", ("carrier_id", "=", False),
                 ("carrier_id", "not in", collect_carriers.ids),
        ]

    @api.model
    def _gabion_align_collect_routes(self, warehouses):
        """Point each AU 'Collect in 2 steps' push rule at the Collect type.

        Corten's collect route was still pushing with the Delivery type, so its
        collect orders were booked under Delivery. Gabion's already used its
        Collect type. Align both, so the split is by operation type (robust),
        not by carrier.
        """
        Route = self.env["stock.route"].sudo()
        Rule = self.env["stock.rule"].sudo()
        for warehouse in warehouses:
            collect_type = self.search([
                ("company_id", "=", warehouse.company_id.id),
                ("name", "ilike", "collect"),
            ], limit=1)
            if not collect_type:
                continue
            routes = Route.search([
                ("name", "=like", "%s: Collect%%" % warehouse.name),
            ])
            rules = Rule.search([
                ("route_id", "in", routes.ids),
                ("action", "=", "push"),
                ("location_dest_id.usage", "=", "customer"),
            ])
            wrong = rules.filtered(lambda rule: rule.picking_type_id != collect_type)
            if wrong:
                wrong.picking_type_id = collect_type

    @api.model
    def _gabion_setup_au_overview(self):
        """Assign AU groups/leads, then set the native Overview action domain.

        Idempotent and non-destructive: only fills records that are not already
        grouped, so a manual correction is not overwritten on the next upgrade.
        The domain excludes explicit ids (core `id` field only) so a renamed
        custom field can never leave a stale domain that breaks the screen.
        """
        warehouses = self.env["stock.warehouse"].sudo().search([
            ("code", "in", AU_WAREHOUSE_CODES),
        ])
        self._gabion_align_collect_routes(warehouses)
        in_types = warehouses.in_type_id
        int_types = warehouses.int_type_id
        manufacturing = (
            warehouses.pbm_type_id
            | warehouses.manu_type_id
            | warehouses.sam_type_id
        )
        skip = (manufacturing | int_types).ids

        types = self.search([("warehouse_id", "in", warehouses.ids)]) | manufacturing
        for picking_type in types:
            if picking_type.id in skip or picking_type.au_overview_group:
                continue
            if picking_type.id in in_types.ids:
                picking_type.au_overview_group = "au_receipt"
                continue
            name = (picking_type.name or "").lower()
            if "collect" in name:
                picking_type.au_overview_group = "au_collect"
            elif "pick" in name:
                picking_type.au_overview_group = "au_pick"
            elif picking_type.code == "outgoing":
                picking_type.au_overview_group = "au_delivery"

        for group, _label in AU_GROUPS:
            members = self.search([
                ("au_overview_group", "=", group),
                ("gabion_hide_overview", "=", False),
            ])
            if members and not members.filtered("au_overview_lead"):
                members.sorted("id")[:1].au_overview_lead = True

        # Hide the manufacturing steps, both AU Internal Transfer types, and the
        # non-lead records of each AU group. Everything else (other companies)
        # shows. Only the core `id` field is referenced, so this is rename-proof.
        hidden = self.search([("gabion_hide_overview", "=", True)]).ids
        nonlead = self.search([
            "&", ("au_overview_group", "!=", False),
                 ("au_overview_lead", "=", False),
        ]).ids
        excluded = list(set(hidden) | set(nonlead) | set(int_types.ids))
        action = self.env.ref(
            "stock.stock_picking_type_action", raise_if_not_found=False
        )
        if action:
            action.domain = "[('id', 'not in', %s)]" % excluded

    def _compute_picking_count(self):
        super()._compute_picking_count()
        Picking = self.env["stock.picking"]
        for record in self.filtered("au_overview_group"):
            picking_domain = record._au_picking_domain()
            for field_name, domain in COUNT_DOMAINS.items():
                record[field_name] = Picking.search_count(
                    domain + [("state", "not in", ("done", "cancel"))] + picking_domain
                )

    def _compute_move_count(self):
        super()._compute_move_count()
        Move = self.env["stock.move"]
        for record in self.filtered("au_overview_group"):
            record.count_move_ready = Move.search_count([
                ("state", "=", "assigned"),
                ("picking_type_id", "in", record._au_sibling_ids()),
            ])

    def _get_aggregated_records_by_date(self):
        Picking = self.env["stock.picking"]
        result = []
        for record in self:
            pickings = Picking.search(
                [("state", "in", ["assigned", "waiting", "confirmed"])]
                + record._au_picking_domain()
            )
            result.append((
                record.id,
                pickings.mapped("scheduled_date"),
                self.env._("Transfers"),
            ))
        return result

    def _get_action(self, action_xmlid):
        action = super()._get_action(action_xmlid)
        if self.au_overview_group:
            action["domain"] = self._au_picking_domain()
        return action

    def get_action_picking_type_moves_analysis(self):
        action = super().get_action_picking_type_moves_analysis()
        if self.au_overview_group:
            action["domain"] = [
                ("picking_type_id", "in", self._au_sibling_ids()),
            ]
        return action
