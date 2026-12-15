from odoo import fields, models


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    is_internal_delivery = fields.Boolean(
        string="Internal Delivery",
        help="Use this carrier for internal last-mile delivery runs.",
    )
