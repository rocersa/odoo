from datetime import timedelta

from odoo import api, fields, models
from odoo.fields import Domain

DEFAULT_STALE_CALL_TIMEOUT_SECONDS = 120


class VoipCall(models.Model):
    _inherit = "voip.call"

    @api.model
    def _reconcile_stale_calls_timeout(self):
        raw = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param(
                "voip_caller_identity.stale_call_timeout_seconds",
                default=str(DEFAULT_STALE_CALL_TIMEOUT_SECONDS),
            )
        )
        try:
            return max(15, int(raw))
        except (TypeError, ValueError):
            return DEFAULT_STALE_CALL_TIMEOUT_SECONDS

    @api.model
    def reconcile_stale_calls(self, timeout_seconds=None, user=None):
        """Close calls stuck in ``calling`` (the shell closed mid-ring).

        An unanswered incoming call becomes ``missed``; an unconnected outgoing
        call becomes ``aborted``. The phone route calls this on load for the
        current user and a cron sweeps everyone every minute.
        """
        if timeout_seconds is None:
            timeout_seconds = self._reconcile_stale_calls_timeout()
        cutoff = fields.Datetime.now() - timedelta(seconds=timeout_seconds)
        domain = Domain("state", "=", "calling") & Domain("create_date", "<", cutoff)
        if user:
            domain &= Domain("user_id", "=", user.id)
        stale = self.sudo().search(domain)
        if not stale:
            return {"missed": 0, "aborted": 0}
        incoming = stale.filtered(lambda call: call.direction == "incoming")
        outgoing = stale - incoming
        if incoming:
            incoming.write({"state": "missed"})
        if outgoing:
            outgoing.write({"state": "aborted"})
        return {"missed": len(incoming), "aborted": len(outgoing)}
