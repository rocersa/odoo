# -*- coding: utf-8 -*-
# Copyright 2024 Sveltware Solutions

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    sitemap_hide_shop = fields.Boolean(
        string="Hide /shop from sitemap",
        related='website_id.sitemap_hide_shop',
        readonly=False,
    )
