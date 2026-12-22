/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";
import { UserAgent } from "@voip/core/user_agent_service";
import { Voip } from "@voip/core/voip_service";
import { voipService } from "@voip/core/voip_service";
import { registry } from "@web/core/registry";
import { PhoneShellRequired } from "./phone_shell_required";

// The Odoo softphone registers one SIP contact per page that starts the VoIP
// stack. Staff keep several Odoo tabs open, and FreePBX caps an extension's
// AOR contacts; the browser PWA could not raise itself on an incoming call and
// was rejected. VoIP therefore starts only on the phone route (/voip/phone) and
// only inside the Rocersa Phone desktop shell: the shell's single-instance lock
// keeps exactly one SIP registration per machine, tagged with its machine ID.
// Ordinary browser tabs and the main Odoo webclient get no softphone.

export function isPhoneRoute() {
    if (session.voip_phone_route) {
        return true;
    }
    try {
        return window.location.pathname.replace(/\/+$/, "") === "/voip/phone";
    } catch {
        return false;
    }
}

export function isPhoneShell() {
    return isPhoneRoute() && Boolean(window.rocersaPhone?.isDesktop);
}

patch(UserAgent.prototype, {
    async init() {
        if (!isPhoneShell()) {
            return;
        }
        return super.init(...arguments);
    },
});

patch(Voip.prototype, {
    get canCall() {
        return isPhoneShell() && super.canCall;
    },
});

patch(voipService, {
    async start() {
        const voip = await super.start(...arguments);
        if (!isPhoneShell()) {
            registry.category("systray").remove("voip");
            registry.category("main_components").remove("voip.SoftphoneContainer");
            if (isPhoneRoute()) {
                registry.category("main_components").add(
                    "voip_caller_identity.PhoneShellRequired",
                    { Component: PhoneShellRequired }
                );
            }
        } else {
            voip.softphone?.show();
        }
        return voip;
    },
});
