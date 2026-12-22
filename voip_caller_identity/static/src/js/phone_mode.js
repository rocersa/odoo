/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { WebClient } from "@web/webclient/webclient";
import { Softphone } from "@voip/softphone/softphone";
import { isPhoneRoute } from "./phone_route_guard";

// In the phone route the webclient renders as the phone only: no navbar, no
// action manager and no default app. The softphone itself is opened full-screen
// by the phone_route_guard stylesheet and the softphone model.

patch(WebClient.prototype, {
    setup() {
        super.setup(...arguments);
        this.phoneMode = isPhoneRoute();
    },
    async loadRouterState() {
        if (this.phoneMode) {
            return;
        }
        return super.loadRouterState(...arguments);
    },
    _loadDefaultApp() {
        if (this.phoneMode) {
            return;
        }
        return super._loadDefaultApp(...arguments);
    },
});

patch(Softphone.prototype, {
    get phoneMachineId() {
        return window.rocersaPhone?.machineId || "";
    },
});
