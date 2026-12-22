from datetime import timedelta
from http import HTTPStatus

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.tests.common import HttpCase, new_test_user


@tagged("post_install", "-at_install")
class TestVoipPhoneRouteHelpers(TransactionCase):
    def test_reconcile_closes_stale_calls(self):
        user = new_test_user(self.env, login="phone-reconcile-user")
        Call = self.env["voip.call"].with_user(user)
        stale_incoming = Call.create({
            "phone_number": "+61400000001",
            "direction": "incoming",
            "user_id": user.id,
        })
        stale_outgoing = Call.create({
            "phone_number": "+61400000002",
            "direction": "outgoing",
            "user_id": user.id,
        })
        fresh_incoming = Call.create({
            "phone_number": "+61400000003",
            "direction": "incoming",
            "user_id": user.id,
        })
        stale_time = fields.Datetime.now() - timedelta(minutes=10)
        self.env.cr.execute(
            "UPDATE voip_call SET create_date = %s WHERE id IN %s",
            (stale_time, (stale_incoming.id, stale_outgoing.id)),
        )
        stale_incoming.invalidate_recordset()
        stale_outgoing.invalidate_recordset()
        fresh_incoming.invalidate_recordset()

        result = self.env["voip.call"].reconcile_stale_calls(
            timeout_seconds=120, user=user
        )

        self.assertEqual(result, {"missed": 1, "aborted": 1})
        self.assertEqual(stale_incoming.state, "missed")
        self.assertEqual(stale_outgoing.state, "aborted")
        self.assertEqual(fresh_incoming.state, "calling")

    def test_register_heartbeat_upserts_one_device_per_machine(self):
        user = new_test_user(self.env, login="phone-heartbeat-user")
        other = new_test_user(self.env, login="phone-heartbeat-other")
        Device = self.env["voip.phone.device"].with_user(user)

        first = Device.register_heartbeat("ABCD-1234", voip_username="1000")
        second = Device.register_heartbeat("abcd-1234", voip_username="1001")

        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["machine_id"], "abcd-1234")
        self.assertEqual(second["voip_username"], "1001")
        devices = self.env["voip.phone.device"].sudo().search([
            ("machine_id", "=", "abcd-1234"),
            ("user_id", "=", user.id),
        ])
        self.assertEqual(len(devices), 1)
        self.assertFalse(
            self.env["voip.phone.device"].with_user(other).search([
                ("machine_id", "=", "abcd-1234"),
            ])
        )


@tagged("post_install", "-at_install")
class TestVoipPhoneRoute(HttpCase):
    def test_phone_route_requires_login(self):
        response = self.url_open("/voip/phone", allow_redirects=False)
        self.assertIn(response.status_code, (HTTPStatus.FOUND, HTTPStatus.SEE_OTHER))
        self.assertIn("/web/login", response.headers.get("Location", ""))

    def test_phone_route_renders_phone_shell_page(self):
        user = new_test_user(self.env, login="phone-route-user")
        self.authenticate(user.login, user.password)

        response = self.url_open("/voip/phone")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        body = response.content.decode("utf-8")
        self.assertIn("o_voip_phone_shell", body)
        self.assertIn("Rocersa Phone", body)
        self.assertIn('"voip_phone_route": true', body)

    def test_main_webclient_stays_out_of_phone_mode(self):
        user = new_test_user(self.env, login="phone-main-web-user")
        self.authenticate(user.login, user.password)

        response = self.url_open("/odoo")
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertIn('"voip_phone_route": false', response.content.decode("utf-8"))
