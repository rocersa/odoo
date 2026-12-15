from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    delivery_shared_yard = fields.Boolean(
        string="Delivery Shared Yard",
        help=(
            "Set on the parent company to allow internal delivery runs to "
            "combine pickings from this company and its branches."
        ),
    )

    @api.model
    def _get_delivery_shared_company_ids(self):
        roots = self.sudo().search([("delivery_shared_yard", "=", True)])
        if not roots:
            return self.browse()
        companies = self.sudo().search([("id", "child_of", roots.ids)])
        return companies & self.env.user.sudo().company_ids

    @api.model
    def _get_delivery_shared_company_tree_ids(self, company):
        if isinstance(company, int):
            company = self.browse(company)
        if not company:
            return self.browse()
        root = self.browse()
        if company.root_id.delivery_shared_yard:
            root = company.root_id
        elif company.delivery_shared_yard:
            root = company
        if not root:
            return self.browse()
        return self.sudo().search([("id", "child_of", root.id)])

    @api.model
    def _delivery_company_is_in_shared_yard(self, company):
        if isinstance(company, int):
            company = self.browse(company)
        if not company:
            return False
        tree = self._get_delivery_shared_company_tree_ids(company)
        return company.id in tree.ids
