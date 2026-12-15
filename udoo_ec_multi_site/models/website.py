# -*- coding: utf-8 -*-
# Copyright 2024 Sveltware Solutions

from odoo import fields, models


class Website(models.Model):
    _inherit = 'website'

    sitemap_hide_shop = fields.Boolean(
        string='Hide /shop from sitemap',
        default=False,
        help="Drop the whole /shop subtree (shop root, categories and "
             "products) from sitemap.xml. Set this while the Odoo storefront "
             "is blocked at the edge, so the sitemap does not advertise URLs "
             "that return 403 to a crawler.",
    )

    def _enumerate_pages(self, query_string=None, force=False):
        """Filter the sitemap to respect the per-website product/category
        restrictions and to drop /shop when the storefront is blocked.

        ``sitemap_products`` and ``sitemap_shop`` only look at
        ``website_id`` (which is empty on the shared catalogue), so without
        this filter every country sitemap lists every product. ``public_website_ids``
        is the restriction the multi-site module actually enforces.
        """
        hide_shop = self.sitemap_hide_shop
        if hide_shop:
            hidden_ids = None
        else:
            hidden_ids = {
                'product.template': self._sitemap_restricted_ids('product.template'),
                'product.public.category': self._sitemap_restricted_ids('product.public.category'),
            }
        for page in super()._enumerate_pages(query_string=query_string, force=force):
            if self._sitemap_drop_loc(page.get('loc') or '', hide_shop, hidden_ids):
                continue
            yield page

    def _sitemap_restricted_ids(self, model):
        """Ids of ``model`` records restricted to websites other than this
        one, and therefore not visible here."""
        records = self.env[model].sudo().search([
            ('public_website_ids', '!=', False),
            ('public_website_ids', 'not in', self.ids),
        ])
        return set(records.ids)

    def _sitemap_drop_loc(self, loc, hide_shop, hidden_ids):
        path = loc.split('?', 1)[0].split('#', 1)[0]
        if path != '/shop' and not path.startswith('/shop/'):
            return False
        if hide_shop:
            return True
        prefix = '/shop/category/'
        if path.startswith(prefix):
            slug = path[len(prefix):]
            model = 'product.public.category'
        else:
            slug = path[len('/shop/'):]
            model = 'product.template'
        if not slug or '/' in slug:
            return False
        _name, record_id = self.env['ir.http']._unslug(slug)
        if not record_id:
            return False
        return record_id in hidden_ids.get(model, ())
