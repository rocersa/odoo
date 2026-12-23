from odoo.tests import TransactionCase, tagged, new_test_user


@tagged("post_install", "-at_install")
class TestCallerIdentityAccess(TransactionCase):
    def test_global_identity_visible_to_regular_user(self):
        user = new_test_user(self.env, login="caller-id-user")
        identity = self.env["voip.caller.identity"].sudo().create({
            "name": "Global ID",
            "phone_number": "+6491234567",
            "company_id": False,
        })
        allowed = self.env["voip.caller.identity"].with_user(user).get_allowed_identities()
        self.assertIn(identity.id, [a["id"] for a in allowed])

    def test_assigned_identity_hidden_from_other_user(self):
        user = new_test_user(self.env, login="caller-id-user-a")
        other = new_test_user(self.env, login="caller-id-user-b")
        identity = self.env["voip.caller.identity"].sudo().create({
            "name": "Assigned ID",
            "phone_number": "+61291234567",
            "company_id": False,
            "user_ids": [(6, 0, [user.id])],
        })
        allowed_a = self.env["voip.caller.identity"].with_user(user).get_allowed_identities()
        allowed_b = self.env["voip.caller.identity"].with_user(other).get_allowed_identities()
        self.assertIn(identity.id, [a["id"] for a in allowed_a])
        self.assertNotIn(identity.id, [a["id"] for a in allowed_b])

    def test_config_readable_by_regular_user(self):
        user = new_test_user(self.env, login="caller-id-config-user")
        config = self.env["voip.caller.identity"].with_user(user).get_caller_identity_config()
        self.assertEqual(config["sip_header_name"], "X-Outbound-CallerID")
        self.assertEqual(config["sip_header_format"], "number_only")
        self.assertEqual(config["fallback_behaviour"], "user_default")
        self.assertEqual(config["invalid_identity_action"], "fallback")
