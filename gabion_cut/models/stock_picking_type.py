# -*- coding: utf-8 -*-

from odoo import api, fields, models

AU_GROUPS = [
    ("au_receipt", "AU Receipt"),
    ("au_pick", "AU Pick"),
    ("au_delivery", "AU Delivery"),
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
        help="One operation per AU company that can render as the combined card. "
             "Only the active company's lead is shown at a time.",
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

    @api.depends("code", "au_overview_group", "au_overview_lead", "company_id")
    def _compute_show_picking_type(self):
        super()._compute_show_picking_type()
        leads = self.filtered(lambda r: r.au_overview_lead and r.au_overview_group)
        for group in set(leads.mapped("au_overview_group")):
            group_leads = self.search([
                ("au_overview_group", "=", group),
                ("au_overview_lead", "=", True),
            ])
            # Prefer the lead in the active company; otherwise the first one.
            chosen = (
                group_leads.filtered(lambda r: r.company_id == self.env.company)
                or group_leads.sorted("id")[:1]
            )
            for record in self.filtered(lambda r: r.au_overview_group == group):
                record.show_picking_type = record in chosen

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
        """The `stock.picking` domain a grouped card represents (by operation
        type; Collect vs Delivery is shown by the carrier column)."""
        self.ensure_one()
        return [("picking_type_id", "in", self._au_sibling_ids())]

    @api.model
    def _gabion_setup_au_overview(self):
        """Assign AU groups/leads, then set the native Overview action domain.

        Idempotent and non-destructive: only fills records that are not already
        grouped, so a manual correction is not overwritten on the next upgrade.
        The domain excludes explicit ids (core `id` field only) so a renamed
        custom field can never leave a stale domain that breaks the screen.
        """
        self = self.sudo()
        warehouses = self.env["stock.warehouse"].sudo().search([
            ("code", "in", AU_WAREHOUSE_CODES),
        ])
        in_types = warehouses.in_type_id
        int_types = warehouses.int_type_id
        manufacturing = (
            warehouses.pbm_type_id
            | warehouses.manu_type_id
            | warehouses.sam_type_id
        )
        skip = (manufacturing | int_types).ids

        legacy = self.search([("au_overview_group", "=", "au_collect")])
        if legacy:
            legacy.write({"au_overview_group": "au_delivery", "au_overview_lead": False})

        types = self.search([("warehouse_id", "in", warehouses.ids)]) | manufacturing
        for picking_type in types:
            if picking_type.id in skip or picking_type.au_overview_group:
                continue
            if picking_type.id in in_types.ids:
                picking_type.au_overview_group = "au_receipt"
                continue
            name = (picking_type.name or "").lower()
            if "pick" in name:
                picking_type.au_overview_group = "au_pick"
            elif picking_type.code == "outgoing":
                picking_type.au_overview_group = "au_delivery"

        # One lead per AU company, so the grouped card is visible whichever of
        # the AU companies is the one currently selected. The overview still
        # renders a single card: _compute_show_picking_type picks the lead for
        # the active company and hides the others.
        for group, _label in AU_GROUPS:
            members = self.search([
                ("au_overview_group", "=", group),
                ("gabion_hide_overview", "=", False),
            ])
            for company in members.mapped("company_id"):
                company_members = members.filtered(
                    lambda t, company=company: t.company_id == company
                )
                if not company_members.filtered("au_overview_lead"):
                    company_members.sorted("id")[:1].au_overview_lead = True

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
            # Title the combined list with the AU label, not the lead record's
            # name (e.g. "AU Delivery", not "Corten Steel AU: ...").
            action["name"] = self.au_overview_label
            action["display_name"] = self.au_overview_label
        return action

    def get_action_picking_type_moves_analysis(self):
        action = super().get_action_picking_type_moves_analysis()
        if self.au_overview_group:
            action["domain"] = [
                ("picking_type_id", "in", self._au_sibling_ids()),
            ]
        return action
