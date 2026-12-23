from odoo import http
from odoo.exceptions import AccessError
from odoo.http import request
from odoo.service import security
from odoo.tools.misc import hmac

from odoo.addons.web.controllers.utils import ensure_db, is_user_internal


class VoipPhoneController(http.Controller):
    """The phone-only page loaded by the Rocersa Phone desktop shell.

    It boots the normal Odoo web client assets (which carry the VoIP stack and
    the caller-identity patches) without the webclient chrome, and sets
    ``voip_phone_route`` so the client-side guard only registers SIP on this
    route.
    """

    @http.route("/voip/phone", type="http", auth="none", methods=["GET"], sitemap=False)
    def phone_page(self, **kw):
        ensure_db()
        if not request.session.uid:
            return request.redirect_query(
                "/web/login",
                query={"redirect": request.httprequest.full_path},
                code=303,
            )
        if not security.check_session(request.session, request.env, request):
            raise http.SessionExpiredException("Session expired")
        if not is_user_internal(request.session.uid):
            return request.redirect("/web/login_successful", 303)

        request.session.touch()
        request.update_env(user=request.session.uid)
        try:
            if request.env.user:
                request.env.user._on_webclient_bootstrap()
            # Close rows that were left in "calling" when the shell closed or
            # crashed, before the client opens its calls list.
            request.env["voip.call"].reconcile_stale_calls(user=request.env.user)
            context = request.env["ir.http"].webclient_rendering_context()
            hmac_payload = request.env.user._session_token_get_values()
            session_info = context.get("session_info")
            if session_info is not None:
                session_info["browser_cache_secret"] = hmac(
                    request.env(su=True), "browser_cache_key", hmac_payload
                )
                session_info["voip_phone_route"] = True
            response = request.render(
                "voip_caller_identity.phone_bootstrap", qcontext=context
            )
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Cache-Control"] = "no-store"
            return response
        except AccessError:
            return request.redirect("/web/login?error=access")
