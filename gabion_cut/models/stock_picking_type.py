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
    def _au_accessible_companies(self):
        """The AU yard companies this user may see, active or not.

        The card amalgamates the AU yard across these companies, so it shows
        combined counts even when only one of them (or the parent) is active.
        """
        Warehouse = self.env["stock.warehouse"].sudo()
        au_companies = Warehouse.search([
            ("code", "in", AU_WAREHOUSE_CODES),
        ]).company_id
        return au_companies & self.env.user.company_ids

    def _au_sibling_ids(self):
        """The operation types whose counts this record represents.

        Every type in the group in an AU company the user may access, whether
        or not that company is currently active, so the counts are combined
        across the whole AU yard.
        """
        self.ensure_one()
        if not self.au_overview_group:
            return self.ids
        companies = self._au_accessible_companies()
        if not companies:
            return []
        return self.sudo().search([
            ("au_overview_group", "=", self.au_overview_group),
            ("company_id", "in", companies.ids),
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

        # One lead per group. The action domain hides every other grouped type
        # and the company rule lets the lead through whichever company is
        # active, so there is exactly one card and no blank placeholders.
        for group, _label in AU_GROUPS:
            members = self.search([
                ("au_overview_group", "=", group),
                ("gabion_hide_overview", "=", False),
            ])
            if not members:
                continue
            keep = (members.filtered("au_overview_lead") or members).sorted("id")[:1]
            members.filtered(
                lambda t, keep=keep: t.au_overview_lead and t != keep
            ).write({"au_overview_lead": False})
            keep.au_overview_lead = True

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

        # The lead lives in one company, but the overview filters by company.
        # Let AU leads through whichever company is active; counts are still
        # limited to the AU companies the user may access.
        rule = self.env.ref(
            "stock.stock_picking_type_rule", raise_if_not_found=False
        )
        if rule:
            rule.domain_force = (
                "['|', ('company_id', 'in', company_ids), "
                "'&', ('au_overview_group', '!=', False), "
                "('au_overview_lead', '=', True)]"
            )

    def _compute_picking_count(self):
        super()._compute_picking_count()
        # sudo + an explicit accessible-company filter: the card counts the
        # whole AU yard for this user, not only the active company.
        Picking = self.env["stock.picking"].sudo()
        for record in self.filtered("au_overview_group"):
            companies = record._au_accessible_companies()
            if not companies:
                for field_name in COUNT_DOMAINS:
                    record[field_name] = 0
                continue
            picking_domain = record._au_picking_domain() + [
                ("company_id", "in", companies.ids),
            ]
            for field_name, domain in COUNT_DOMAINS.items():
                record[field_name] = Picking.search_count(
                    domain + [("state", "not in", ("done", "cancel"))] + picking_domain
                )

    def _compute_move_count(self):
        super()._compute_move_count()
        Move = self.env["stock.move"].sudo()
        for record in self.filtered("au_overview_group"):
            companies = record._au_accessible_companies()
            if not companies:
                record.count_move_ready = 0
                continue
            record.count_move_ready = Move.search_count([
                ("state", "=", "assigned"),
                ("picking_type_id", "in", record._au_sibling_ids()),
                ("company_id", "in", companies.ids),
            ])

    def _get_aggregated_records_by_date(self):
        Picking = self.env["stock.picking"].sudo()
        result = []
        for record in self:
            companies = record._au_accessible_companies()
            pickings = Picking.search(
                [("state", "in", ["assigned", "waiting", "confirmed"])]
                + record._au_picking_domain()
                + ([("company_id", "in", companies.ids)] if companies else [])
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
            companies = self._au_accessible_companies()
            if companies:
                # Show the same AU companies the card counts.
                context = dict(action.get("context") or {})
                context["allowed_company_ids"] = companies.ids
                action["context"] = context
        return action

    def get_action_picking_type_moves_analysis(self):
        action = super().get_action_picking_type_moves_analysis()
        if self.au_overview_group:
            action["domain"] = [
                ("picking_type_id", "in", self._au_sibling_ids()),
            ]
        return action
