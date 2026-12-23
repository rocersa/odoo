from odoo import models
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    def session_info(self):
        res = super().session_info()
        try:
            path = request.httprequest.path or ""
        except Exception:  # noqa: BLE001 - non-HTTP callers have no request
            path = ""
        res["voip_phone_route"] = path.rstrip("/") == "/voip/phone"
        return res
