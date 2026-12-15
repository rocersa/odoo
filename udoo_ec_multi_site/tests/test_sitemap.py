# -*- coding: utf-8 -*-
# Copyright 2024 Sveltware Solutions

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestShopSitemapFilter(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website_a = cls.env['website'].create({'name': 'Site A', 'domain': 'https://a.example'})
        cls.website_b = cls.env['website'].create({'name': 'Site B', 'domain': 'https://b.example'})
        cls.product_shared = cls.env['product.template'].create({
            'name': 'Shared Product',
            'sale_ok': True,
            'is_published': True,
            'list_price': 1.0,
        })
        cls.product_a_only = cls.env['product.template'].create({
            'name': 'A Only Product',
            'sale_ok': True,
            'is_published': True,
            'list_price': 1.0,
            'public_website_ids': [(6, 0, cls.website_a.ids)],
        })
        cls.category_a_only = cls.env['product.public.category'].create({
            'name': 'A Only Category',
            'public_website_ids': [(6, 0, cls.website_a.ids)],
        })

    def _locs(self, website):
        pages = website.with_context(website_id=website.id)._enumerate_pages()
        return {page['loc'] for page in pages}

    def _slug(self, record):
        return self.env['ir.http']._slug(record)

    def test_shop_hidden_when_flag_set(self):
        self.website_a.sitemap_hide_shop = True
        locs = self._locs(self.website_a)
        self.assertFalse(
            [loc for loc in locs if loc == '/shop' or loc.startswith('/shop/')],
            "No /shop entry may remain when sitemap_hide_shop is set",
        )
        self.assertIn('/contactus', locs, "Content pages must still be listed")

    def test_shop_kept_when_flag_clear(self):
        self.website_a.sitemap_hide_shop = False
        locs = self._locs(self.website_a)
        self.assertIn('/shop', locs)

    def test_product_restricted_to_other_website_not_listed(self):
        self.website_a.sitemap_hide_shop = False
        self.website_b.sitemap_hide_shop = False
        shared = '/shop/%s' % self._slug(self.product_shared)
        a_only = '/shop/%s' % self._slug(self.product_a_only)
        locs_a = self._locs(self.website_a)
        locs_b = self._locs(self.website_b)
        self.assertIn(shared, locs_a)
        self.assertIn(shared, locs_b)
        self.assertIn(a_only, locs_a)
        self.assertNotIn(a_only, locs_b)

    def test_category_restricted_to_other_website_not_listed(self):
        self.website_a.sitemap_hide_shop = False
        self.website_b.sitemap_hide_shop = False
        a_only = '/shop/category/%s' % self._slug(self.category_a_only)
        self.assertIn(a_only, self._locs(self.website_a))
        self.assertNotIn(a_only, self._locs(self.website_b))
