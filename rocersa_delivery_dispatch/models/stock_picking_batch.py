from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


class StockPickingBatch(models.Model):
    _inherit = "stock.picking.batch"

    is_shared_yard_run = fields.Boolean(
        string="Shared Yard Run",
        compute="_compute_delivery_run_flags",
    )
    is_mixed_run = fields.Boolean(
        string="Mixed-Company Run",
        compute="_compute_delivery_run_flags",
    )
    run_company_id = fields.Many2one(
        "res.company",
        string="Company / Yard",
        related="company_id",
        readonly=True,
    )
    has_dispatch_management = fields.Boolean(
        string="Dispatch Management",
        compute="_compute_has_dispatch_management",
        related=False,
    )

    @api.depends(
        "company_id",
        "company_id.delivery_shared_yard",
        "picking_ids",
        "picking_ids.company_id",
    )
    def _compute_delivery_run_flags(self):
        for batch in self:
            shared = bool(batch.company_id.delivery_shared_yard)
            companies = batch.picking_ids.mapped("company_id")
            batch.is_shared_yard_run = shared
            batch.is_mixed_run = bool(
                shared
                and (
                    len(companies) > 1
                    or any(company != batch.company_id for company in companies)
                )
            )

    @api.depends("picking_type_id.dispatch_management", "company_id.delivery_shared_yard")
    def _compute_has_dispatch_management(self):
        for batch in self:
            batch.has_dispatch_management = bool(
                batch.picking_type_id.dispatch_management
                or batch.company_id.delivery_shared_yard
            )

    def _get_shared_yard_allowed_company_ids(self):
        self.ensure_one()
        tree = self.env["res.company"]._get_delivery_shared_company_tree_ids(
            self.company_id
        )
        return tree & self.env.user.sudo().company_ids

    @api.depends(
        "company_id",
        "company_id.delivery_shared_yard",
        "picking_type_id",
        "state",
        "picking_ids",
        "picking_ids.company_id",
    )
    def _compute_allowed_picking_ids(self):
        allowed_picking_states = ["waiting", "confirmed", "assigned"]
        for batch in self:
            domain_states = list(allowed_picking_states)
            if batch.state == "draft":
                domain_states.append("draft")
            if batch.company_id.delivery_shared_yard:
                domain = [
                    ("company_id", "in", batch._get_shared_yard_allowed_company_ids().ids),
                    ("state", "in", domain_states),
                    ("picking_type_code", "=", "outgoing"),
                ]
                if (
                    batch.picking_type_id
                    and len(batch.picking_ids.mapped("company_id")) <= 1
                ):
                    domain.append(("picking_type_id", "=", batch.picking_type_id.id))
            else:
                domain = [
                    ("company_id", "=", batch.company_id.id),
                    ("state", "in", domain_states),
                ]
                if batch.picking_type_id:
                    domain.append(("picking_type_id", "=", batch.picking_type_id.id))
            batch.allowed_picking_ids = self.env["stock.picking"].search(domain)

    def _sync_shared_run_picking_type(self):
        for batch in self.filtered(lambda b: b.company_id.delivery_shared_yard):
            if batch.picking_type_id and (
                batch.picking_type_id.company_id != batch.company_id
                or len(batch.picking_ids.mapped("company_id")) > 1
            ):
                batch.picking_type_id = False

    def _get_delivery_run_name(self, company):
        sequence = (
            self.env["ir.sequence"]
            .with_company(company)
            .next_by_code("picking.delivery.run")
        )
        return sequence or _("New")

    @api.model
    def _prepare_name(self, picking_type, sequence_code, company_id):
        company = (
            company_id
            if isinstance(company_id, models.BaseModel)
            else self.env["res.company"].browse(company_id)
        )
        if company.delivery_shared_yard:
            return self._get_delivery_run_name(company)
        return super()._prepare_name(picking_type, sequence_code, company_id)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            name = vals.get("name")
            if not name or name in ("/", _("New")):
                company_id = vals.get("company_id") or self.env.company.id
                company = self.env["res.company"].browse(company_id)
                if company.delivery_shared_yard:
                    vals["name"] = self._get_delivery_run_name(company)
        batches = super().create(vals_list)
        batches._sync_shared_run_picking_type()
        return batches

    def write(self, vals):
        if vals.get("picking_type_id"):
            picking_type = self.env["stock.picking.type"].browse(vals["picking_type_id"])
            if picking_type.company_id:
                blocked = self.filtered(
                    lambda batch: batch.company_id.delivery_shared_yard
                    and batch.company_id != picking_type.company_id
                )
                if blocked:
                    if blocked == self:
                        vals = dict(vals)
                        vals.pop("picking_type_id")
                        if not vals:
                            return True
                        return super().write(vals)
                    res = (self - blocked).write(dict(vals))
                    remaining_vals = {
                        key: value
                        for key, value in vals.items()
                        if key != "picking_type_id"
                    }
                    if remaining_vals:
                        return blocked.write(remaining_vals)
                    return res
        names = {
            batch: batch.name
            for batch in self.filtered(lambda b: b.company_id.delivery_shared_yard)
        }
        res = super().write(vals)
        for batch, name in names.items():
            if batch.name != name:
                super(StockPickingBatch, batch).write({"name": name})
        if any(key in vals for key in ("picking_ids", "picking_type_id", "company_id")):
            self._sync_shared_run_picking_type()
        return res

    def _sanity_check(self):
        shared_batches = self.filtered(lambda b: b.company_id.delivery_shared_yard)
        other_batches = self - shared_batches
        if other_batches:
            super(StockPickingBatch, other_batches)._sanity_check()
        for batch in shared_batches:
            if not batch.picking_ids <= batch.allowed_picking_ids:
                erroneous_pickings = batch.picking_ids - batch.allowed_picking_ids
                raise UserError(
                    _(
                        "The following transfers cannot be added to delivery run %(batch)s. "
                        "Please check their states, companies and operation types.\n\n"
                        "Incompatibilities: %(incompatible_transfers)s",
                        batch=batch.name,
                        incompatible_transfers=erroneous_pickings.mapped("name"),
                    )
                )

    def _check_company(self, fnames=None):
        check_fnames = list(self._fields) if fnames is None else list(fnames)
        check_fnames = [
            name
            for name in check_fnames
            if name not in ("company_id", "company_ids", "picking_ids")
        ]
        super()._check_company(check_fnames)
        for batch in self:
            pickings = batch.picking_ids
            if not pickings:
                continue
            if batch.company_id.delivery_shared_yard:
                shared_ids = self.env[
                    "res.company"
                ]._get_delivery_shared_company_tree_ids(batch.company_id).ids
                incompatible = pickings.filtered(
                    lambda p: p.company_id.id not in shared_ids
                )
            else:
                incompatible = pickings.filtered(
                    lambda p: p.company_id != batch.company_id
                )
            if incompatible:
                raise UserError(
                    _(
                        "The following transfers cannot be linked to batch %(batch)s "
                        "because they belong to another company: %(pickings)s",
                        batch=batch.display_name,
                        pickings=", ".join(incompatible.mapped("display_name")),
                    )
                )

    def _set_moves_destination_to_dock(self):
        standard = self.filtered(lambda b: not b.is_mixed_run)
        if standard:
            super(StockPickingBatch, standard)._set_moves_destination_to_dock()

    def _prepare_delivery_run_companies(self):
        self.ensure_one()
        pickings = self.env["stock.picking"].sudo().search([
            ("batch_id", "=", self.id),
            ("state", "not in", ("cancel", "done")),
        ])
        companies = pickings.mapped("company_id")
        missing = companies - self.env.user.sudo().company_ids
        if missing:
            raise AccessError(
                _(
                    "You do not have access to the companies of this delivery run: %s",
                    ", ".join(missing.mapped("display_name")),
                )
            )
        allowed = list(
            self.env.context.get("allowed_company_ids") or self.env.companies.ids
        )
        for company in companies:
            if company.id not in allowed:
                allowed.append(company.id)
        return self.with_context(allowed_company_ids=allowed)

    def action_confirm(self):
        if not self.filtered(lambda b: b.company_id.delivery_shared_yard):
            return super().action_confirm()
        self.ensure_one()
        self = self._prepare_delivery_run_companies()
        if not self.picking_ids:
            raise UserError(_("You have to set some pickings to batch."))
        self.picking_ids.action_confirm()
        self._check_company()
        self.state = "in_progress"
        return True

    def action_assign(self):
        if not self.filtered(lambda b: b.company_id.delivery_shared_yard):
            return super().action_assign()
        self.ensure_one()
        self = self._prepare_delivery_run_companies()
        return self.picking_ids.action_assign()

    def action_picking_map_view(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "rocersa_delivery_dispatch.action_delivery_run_map"
        )
        action["domain"] = [("id", "in", self.picking_ids.ids)]
        context = dict(self.env.context)
        partner = self.company_id.partner_id
        if partner and partner.partner_latitude and partner.partner_longitude:
            context.update({
                "delivery_yard_lat": partner.partner_latitude,
                "delivery_yard_lng": partner.partner_longitude,
                "delivery_yard_name": partner.name,
                "delivery_yard_address": partner.contact_address_complete,
            })
        action["context"] = context
        return action

    def action_done(self):
        def has_no_quantity(picking):
            return all(
                not move.picked or move.product_uom.is_zero(move.quantity)
                for move in picking.move_ids
                if move.state not in ("done", "cancel")
            )

        def is_empty(picking):
            return all(
                move.product_uom.is_zero(move.quantity)
                for move in picking.move_ids
                if move.state not in ("done", "cancel")
            )

        if not self.filtered(lambda b: b.company_id.delivery_shared_yard):
            return super().action_done()
        self.ensure_one()
        self = self._prepare_delivery_run_companies()
        self._check_company()
        pickings = self.mapped("picking_ids").filtered(
            lambda picking: picking.state not in ("cancel", "done")
        )
        empty_waiting_pickings = self.mapped("picking_ids").filtered(
            lambda picking: (
                picking.state in ("waiting", "confirmed")
                and has_no_quantity(picking)
            )
            or (picking.state == "assigned" and is_empty(picking))
        )
        pickings = pickings - empty_waiting_pickings
        empty_pickings = pickings.filtered(has_no_quantity)
        pickings._sanity_check(separate_pickings=False)
        context = {
            "skip_sanity_check": True,
            "pickings_to_detach": empty_waiting_pickings.ids,
            "batches_to_validate": self.ids,
        }
        if len(empty_pickings) != len(pickings):
            pickings = pickings - empty_pickings
            context["pickings_to_detach"] = (
                context["pickings_to_detach"] + empty_pickings.ids
            )
        for picking in pickings:
            picking.message_post(
                body=Markup(
                    "<b>%s:</b> %s <a href=#id=%s&view_type=form&model=stock.picking.batch>%s</a>"
                )
                % (
                    _("Transferred by"),
                    _("Batch Transfer"),
                    picking.batch_id.id,
                    picking.batch_id.name,
                )
            )
        if empty_waiting_pickings:
            self.message_post(
                body=_(
                    "%s was removed from the batch, no quantity processed",
                    Markup(", ").join(
                        [picking._get_html_link() for picking in empty_waiting_pickings]
                    ),
                )
            )
        actions = []
        for company in pickings.mapped("company_id"):
            company_pickings = pickings.filtered(
                lambda picking, company=company: picking.company_id == company
            )
            res = (
                company_pickings.with_company(company)
                .with_context(
                    **dict(context, delivery_run_group_validation=True)
                )
                .button_validate()
            )
            if res is not True:
                actions.append(res)
        return actions[0] if actions else True
