/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { registry } from "@web/core/registry";
import { isDisplayStandalone } from "@web/core/browser/feature_detection";
import { UserAgent } from "@voip/core/user_agent_service";
import { Voip } from "@voip/core/voip_service";
import { voipService } from "@voip/core/voip_service";

// Every browser tab runs its own SIP user agent and registers a contact on the
// extension's AOR. FreePBX caps an AOR at 3 contacts (remove_existing=no), so
// staff who keep several Odoo tabs open can fill the cap and stop a new tab
// from registering. Restrict VoIP to the installed PWA (standalone display
// mode): one app window per device holds the registration, while ordinary
// browser tabs remain usable as extra screens with no softphone.

patch(UserAgent.prototype, {
    async init() {
        if (!isDisplayStandalone()) {
            return;
        }
        return super.init(...arguments);
    },
});

patch(Voip.prototype, {
    get canCall() {
        return isDisplayStandalone() && super.canCall;
    },
});

patch(voipService, {
    async start() {
        const voip = await super.start(...arguments);
        if (!isDisplayStandalone()) {
            registry.category("systray").remove("voip");
            registry.category("main_components").remove("voip.SoftphoneContainer");
        }
        return voip;
    },
});
