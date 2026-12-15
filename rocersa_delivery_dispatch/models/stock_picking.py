from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command


class StockPicking(models.Model):
    _inherit = "stock.picking"

    is_internal_delivery = fields.Boolean(
        string="Internal Delivery",
        compute="_compute_is_internal_delivery",
        search="_search_is_internal_delivery",
    )
    delivery_pending = fields.Boolean(
        string="Pending Delivery",
        compute="_compute_delivery_pending",
        search="_search_delivery_pending",
    )
    delivery_run_id = fields.Many2one(
        "stock.picking.batch",
        string="Delivery Run",
        related="batch_id",
        readonly=True,
    )
    delivery_street = fields.Char(
        string="Delivery Street",
        related="partner_id.street",
    )
    delivery_city = fields.Char(
        string="Delivery City",
        related="partner_id.city",
    )
    delivery_age_hours = fields.Float(
        string="Ready Age (h)",
        compute="_compute_delivery_age_hours",
    )

    @api.depends(
        "picking_type_id.code",
        "location_dest_id.usage",
        "carrier_id.is_internal_delivery",
        "company_id",
        "company_id.delivery_shared_yard",
    )
    def _compute_is_internal_delivery(self):
        shared_company_ids = self.env[
            "res.company"
        ]._get_delivery_shared_company_ids().ids
        for picking in self:
            picking.is_internal_delivery = bool(
                picking.picking_type_code == "outgoing"
                and picking.location_dest_id.usage == "customer"
                and picking.carrier_id.is_internal_delivery
                and picking.company_id.id in shared_company_ids
            )

    def _delivery_boolean_want(self, operator, value):
        if operator not in ("=", "in", "!=", "not in"):
            return None
        if isinstance(value, (list, tuple, set)):
            truthy = any(item in (True, 1, "True") for item in value)
        else:
            truthy = bool(value)
        return truthy if operator in ("=", "in") else not truthy

    def _search_is_internal_delivery(self, operator, value):
        want = self._delivery_boolean_want(operator, value)
        if want is None:
            return NotImplemented
        shared_companies = self.env["res.company"]._get_delivery_shared_company_ids()
        ids = self.search([
            ("picking_type_code", "=", "outgoing"),
            ("location_dest_id.usage", "=", "customer"),
            ("carrier_id.is_internal_delivery", "=", True),
            ("company_id", "in", shared_companies.ids),
        ]).ids
        return [("id", "in" if want else "not in", ids)]

    @api.depends(
        "state",
        "batch_id",
        "is_internal_delivery",
        "picking_type_id.code",
        "location_dest_id.usage",
        "carrier_id.is_internal_delivery",
        "company_id",
        "company_id.delivery_shared_yard",
    )
    def _compute_delivery_pending(self):
        for picking in self:
            picking.delivery_pending = bool(
                picking.state == "assigned"
                and not picking.batch_id
                and picking.is_internal_delivery
            )

    def _search_delivery_pending(self, operator, value):
        want = self._delivery_boolean_want(operator, value)
        if want is None:
            return NotImplemented
        shared_companies = self.env["res.company"]._get_delivery_shared_company_ids()
        ids = self.search([
            ("picking_type_code", "=", "outgoing"),
            ("location_dest_id.usage", "=", "customer"),
            ("carrier_id.is_internal_delivery", "=", True),
            ("company_id", "in", shared_companies.ids),
            ("state", "=", "assigned"),
            ("batch_id", "=", False),
        ]).ids
        return [("id", "in" if want else "not in", ids)]

    @api.depends("create_date")
    def _compute_delivery_age_hours(self):
        now = fields.Datetime.now()
        for picking in self:
            if picking.create_date:
                picking.delivery_age_hours = max(
                    (now - picking.create_date).total_seconds() / 3600.0, 0.0
                )
            else:
                picking.delivery_age_hours = 0.0

    def _check_company(self, fnames=None):
        check_fnames = list(self._fields) if fnames is None else list(fnames)
        check_fnames = [
            name
            for name in check_fnames
            if name not in ("company_id", "company_ids", "batch_id")
        ]
        super()._check_company(check_fnames)
        for picking in self:
            batch = picking.batch_id
            if not batch:
                continue
            if batch.company_id.delivery_shared_yard:
                shared_ids = self.env[
                    "res.company"
                ]._get_delivery_shared_company_tree_ids(batch.company_id).ids
                allowed = picking.company_id.id in shared_ids
            else:
                allowed = picking.company_id == batch.company_id
            if not allowed:
                raise UserError(
                    _(
                        "Company inconsistency: transfer %(picking)s cannot belong to run %(batch)s.",
                        picking=picking.display_name,
                        batch=batch.display_name,
                    )
                )

    def _sync_shared_run_batch_picking_type(self):
        self.mapped("batch_id").filtered(
            lambda batch: batch.company_id.delivery_shared_yard
            and batch.picking_type_id
            and (
                batch.picking_type_id.company_id != batch.company_id
                or len(batch.picking_ids.mapped("company_id")) > 1
            )
        ).write({"picking_type_id": False})

    @api.model_create_multi
    def create(self, vals_list):
        pickings = super().create(vals_list)
        if any(vals.get("batch_id") for vals in vals_list):
            pickings._sync_shared_run_batch_picking_type()
        return pickings

    def write(self, vals):
        if (
            self.env.context.get("delivery_run_group_validation")
            and "batch_id" in vals
            and not vals.get("batch_id")
        ):
            detach_ids = set(self.env.context.get("pickings_to_detach") or [])
            protected = self.filtered(lambda picking: picking.id not in detach_ids)
            if protected == self:
                vals = {key: value for key, value in vals.items() if key != "batch_id"}
                if not vals:
                    return True
                return super().write(vals)
            if protected:
                res = (self - protected).write(dict(vals))
                remaining_vals = {
                    key: value for key, value in vals.items() if key != "batch_id"
                }
                if remaining_vals:
                    return protected.write(remaining_vals)
                return res
        res = super().write(vals)
        if vals.get("batch_id"):
            self._sync_shared_run_batch_picking_type()
        return res

    def action_create_delivery_run(self):
        pickings = self.filtered("delivery_pending")
        if not pickings:
            raise UserError(_("Select at least one pending internal delivery."))
        companies = pickings.mapped("company_id")
        roots = self.env["res.company"].sudo().search(
            [("delivery_shared_yard", "=", True)]
        )
        root = self.env["res.company"]
        for candidate in roots:
            tree_ids = self.env[
                "res.company"
            ]._get_delivery_shared_company_tree_ids(candidate).ids
            if set(companies.ids) <= set(tree_ids):
                root = candidate
                break
        if not root:
            raise UserError(
                _("The selected deliveries are not in a shared delivery yard.")
            )
        batch = self.env["stock.picking.batch"].create({
            "company_id": root.id,
            "picking_ids": [Command.link(picking.id) for picking in pickings],
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Delivery Run"),
            "res_model": "stock.picking.batch",
            "res_id": batch.id,
            "view_mode": "form",
            "target": "current",
        }
