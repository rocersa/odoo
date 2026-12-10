# -*- coding: utf-8 -*-

from odoo import api, fields, models

from .cut_utils import parse_panel_code


class ProductTemplate(models.Model):
    _inherit = "product.template"

    gabion_is_panel = fields.Boolean(
        string="Gabion Panel",
        compute="_compute_gabion_dims",
        store=True,
        index=True,
        help="The internal reference is a Gabion panel code, e.g. Gab4.5-1800-900.",
    )
    gabion_gauge_mm = fields.Float(
        string="Panel Gauge (mm)",
        compute="_compute_gabion_dims",
        store=True,
        digits=(8, 2),
    )
    gabion_length_mm = fields.Integer(
        string="Panel Length (mm)",
        compute="_compute_gabion_dims",
        store=True,
    )
    gabion_height_mm = fields.Integer(
        string="Panel Height (mm)",
        compute="_compute_gabion_dims",
        store=True,
    )

    @api.depends("default_code")
    def _compute_gabion_dims(self):
        for template in self:
            parsed = parse_panel_code(template.default_code)
            if parsed:
                gauge, length, height = parsed
                template.gabion_is_panel = True
                template.gabion_gauge_mm = gauge
                template.gabion_length_mm = length
                template.gabion_height_mm = height
            else:
                template.gabion_is_panel = False
                template.gabion_gauge_mm = 0.0
                template.gabion_length_mm = 0
                template.gabion_height_mm = 0


class ProductProduct(models.Model):
    _inherit = "product.product"

    gabion_is_panel = fields.Boolean(
        string="Gabion Panel",
        compute="_compute_gabion_dims",
        store=True,
        index=True,
    )
    gabion_gauge_mm = fields.Float(
        string="Panel Gauge (mm)",
        compute="_compute_gabion_dims",
        store=True,
        digits=(8, 2),
    )
    gabion_length_mm = fields.Integer(
        string="Panel Length (mm)",
        compute="_compute_gabion_dims",
        store=True,
    )
    gabion_height_mm = fields.Integer(
        string="Panel Height (mm)",
        compute="_compute_gabion_dims",
        store=True,
    )

    @api.depends("default_code", "product_tmpl_id.default_code")
    def _compute_gabion_dims(self):
        for product in self:
            code = product.default_code or product.product_tmpl_id.default_code
            parsed = parse_panel_code(code)
            if parsed:
                gauge, length, height = parsed
                product.gabion_is_panel = True
                product.gabion_gauge_mm = gauge
                product.gabion_length_mm = length
                product.gabion_height_mm = height
            else:
                product.gabion_is_panel = False
                product.gabion_gauge_mm = 0.0
                product.gabion_length_mm = 0
                product.gabion_height_mm = 0

    @property
    def gabion_dims(self):
        self.ensure_one()
        return (self.gabion_length_mm, self.gabion_height_mm)
