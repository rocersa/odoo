from odoo import api, fields, models
from odoo.exceptions import ValidationError


class VoipPhoneDevice(models.Model):
    _name = "voip.phone.device"
    _description = "Rocersa Phone machine registration"
    _order = "last_seen desc, id desc"

    machine_id = fields.Char(required=True, index=True)
    user_id = fields.Many2one(
        "res.users",
        required=True,
        index=True,
        default=lambda self: self.env.user,
        ondelete="cascade",
    )
    voip_username = fields.Char(string="Extension")
    last_seen = fields.Datetime(required=True, default=fields.Datetime.now)
    active = fields.Boolean(default=True)

    _machine_user_uniq = models.Constraint(
        "unique(machine_id, user_id)",
        "A machine can only be registered once per user.",
    )

    @api.constrains("machine_id")
    def _check_machine_id(self):
        for device in self:
            value = (device.machine_id or "").strip()
            if not value or value != device.machine_id or len(value) > 128:
                raise ValidationError("Machine ID must be a non-empty value of at most 128 characters.")

    @api.model
    def register_heartbeat(self, machine_id, voip_username=None):
        """Record that ``machine_id`` is the active phone for this user/extension."""
        normalized = (machine_id or "").strip().lower()
        if not normalized:
            raise ValidationError("Machine ID is required.")
        if len(normalized) > 128:
            raise ValidationError("Machine ID is too long.")
        device = (
            self.sudo()
            .search(
                [("machine_id", "=", normalized), ("user_id", "=", self.env.uid)],
                limit=1,
            )
        )
        vals = {
            "last_seen": fields.Datetime.now(),
            "active": True,
            "voip_username": voip_username or False,
        }
        if device:
            device.write(vals)
        else:
            vals.update({"machine_id": normalized, "user_id": self.env.uid})
            device = self.sudo().create(vals)
        return {
            "id": device.id,
            "machine_id": device.machine_id,
            "voip_username": device.voip_username or False,
        }
