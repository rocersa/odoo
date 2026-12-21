from odoo import _, api, fields, models
from odoo.tools import float_round


class ProductPricelistItem(models.Model):
    _inherit = 'product.pricelist.item'

    _PRICE_EXCLUDED_COMPONENT_CODES = frozenset({'GabBraWire'})

    base = fields.Selection(
        selection_add=[
            ('bom_component_pricelist', 'Component Retail Prices (BoM)'),
        ],
        ondelete={'bom_component_pricelist': 'set default'},
    )
    component_pricelist_id = fields.Many2one(
        comodel_name='product.pricelist',
        string="Component Pricelist",
        check_company=True,
        help="Pricelist applied to each BoM component to obtain its retail price. "
             "The kit price will be the sum of all component retail prices.",
    )

    def _compute_price(self, product, quantity, uom, date, currency=None, **kwargs):
        """Override to use markup (instead of discount) for bom_component_pricelist rules."""
        if self.compute_price == 'formula' and self.base == 'bom_component_pricelist':
            self and self.ensure_one()
            product.ensure_one()
            uom.ensure_one()

            currency = currency or self.currency_id or self.env.company.currency_id

            base_price = self._compute_bom_components_price(product, quantity, uom, date, currency)
            if base_price is None:
                # No component pricelist, or the product is not a BoM kit: this
                # rule does not apply, so keep the product's catalog price.
                return self._compute_catalog_price(product, uom, date, currency)

            product_uom = product.uom_id
            if product_uom != uom:
                convert = lambda p: product_uom._compute_price(p, uom)
            else:
                convert = lambda p: p

            price_limit = base_price
            price = base_price + (base_price * (self.price_markup / 100))
            if self.price_round:
                price = float_round(price, precision_rounding=self.price_round)
            if self.price_surcharge:
                price += convert(self.price_surcharge)
            if self.price_min_margin:
                price = max(price, price_limit + convert(self.price_min_margin))
            if self.price_max_margin:
                price = min(price, price_limit + convert(self.price_max_margin))
            return price

        return super()._compute_price(product, quantity, uom, date, currency=currency, **kwargs)

    def _get_displayed_discount(self, item):
        if item.base == 'bom_component_pricelist':
            return _("markup"), self._get_integer(item.price_markup)
        return super()._get_displayed_discount(item)

    def _get_price_label_base_str(self):
        self.ensure_one()
        if self.base == 'bom_component_pricelist':
            if self.component_pricelist_id:
                return _("component retail (%s)", self.component_pricelist_id.display_name)
            return _("component retail prices")
        return super()._get_price_label_base_str()

    def _compute_base_price(self, product, quantity, uom, date, currency, **kwargs):
        # Core's _compute_base_price only understands 'list_price',
        # 'standard_price' and 'pricelist'; it resolves anything else with
        # product._price_compute(base), which raises KeyError on our custom
        # base. So never hand this base to super().
        if self.base != 'bom_component_pricelist':
            return super()._compute_base_price(product, quantity, uom, date, currency, **kwargs)

        base_price = self._compute_bom_components_price(product, quantity, uom, date, currency)
        if base_price is not None:
            return base_price
        return self._compute_catalog_price(product, uom, date, currency)

    def _compute_bom_components_price(self, product, quantity, uom, date, currency):
        """Sum the component retail prices for a BoM kit.

        Returns None when the rule does not apply (no component pricelist, or
        the product has no BoM), so the caller can fall back.
        """
        if not self.component_pricelist_id:
            return None

        product.ensure_one()

        # Resolve the actual product.product record
        if product._name == 'product.template':
            product_product = product.product_variant_id
        else:
            product_product = product

        bom = self.env['mrp.bom']._bom_find(product_product).get(product_product)
        if not bom:
            return None

        component_pricelist = self.component_pricelist_id
        total = 0.0
        for line in bom.bom_line_ids:
            if line._skip_bom_line(product_product):
                continue
            if (line.product_id.default_code or '').strip() in self._PRICE_EXCLUDED_COMPONENT_CODES:
                continue
            component_price = component_pricelist._get_product_price(
                line.product_id,
                line.product_qty,
                currency=component_pricelist.currency_id,
                uom=line.product_uom_id,
                date=date,
            )
            total += component_price * line.product_qty

        # Normalize to per-unit price for the BoM product
        if bom.product_qty:
            total = total / bom.product_qty

        # Convert from component pricelist currency to the requested currency
        src_currency = component_pricelist.currency_id or self.env.company.currency_id
        if src_currency != currency:
            total = src_currency._convert(total, currency, self.env.company, date, round=False)

        # Convert from BoM product UoM to requested UoM
        product_uom = product.uom_id
        if product_uom != uom:
            total = product_uom._compute_price(total, uom)

        return total

    def _compute_catalog_price(self, product, uom, date, currency):
        """The product's catalog price, converted to the requested currency."""
        src_currency = product.currency_id
        price = product._price_compute('list_price', uom=uom, date=date)[product.id]
        if src_currency != currency:
            price = src_currency._convert(price, currency, self.env.company, date, round=False)
        return price
