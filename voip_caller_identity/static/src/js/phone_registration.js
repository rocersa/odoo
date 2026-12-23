/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { Registerer } from "@voip/core/registerer";
import { UserAgent } from "@voip/core/user_agent_service";
import { isPhoneRoute, isPhoneShell } from "./phone_route_guard";
import { emitPhoneEvent, PHONE_EVENTS } from "./desktop_bridge";

// Associate the single SIP registration with the machine running Rocersa
// Phone: the Windows MachineGuid becomes the Contact URI user (visible in
// `pjsip show contacts`) and is recorded on voip.phone.device when the
// Registerer reaches Registered.

export function sipMachineTag(machineId) {
    return String(machineId || "")
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9.-]/g, "")
        .slice(0, 64);
}

function desktopMachineId() {
    return window.rocersaPhone?.machineId || "";
}

patch(UserAgent.prototype, {
    get sipJsUserAgentConfig() {
        const config = super.sipJsUserAgentConfig;
        const tag = sipMachineTag(desktopMachineId());
        if (tag) {
            config.contactName = `rocersa-phone-${tag}`;
            config.contactParams = {
                ...(config.contactParams || {}),
                transport: "ws",
                "x-rocersa-machine": tag,
            };
            config.userAgentString = `${config.userAgentString} RocersaPhone/${tag}`;
        }
        return config;
    },
});

patch(Registerer.prototype, {
    _onStateChanged(newState) {
        super._onStateChanged(...arguments);
        if (!isPhoneShell() || newState !== SIP.RegistererState.Registered) {
            return;
        }
        const machineId = desktopMachineId();
        if (!machineId || !this.voip) {
            return;
        }
        const voipUsername = this.voip.store?.settings?.voip_username || false;
        emitPhoneEvent(PHONE_EVENTS.registered, { machineId, voipUsername });
        Promise.resolve(
            this.voip.orm.call("voip.phone.device", "register_heartbeat", [], {
                machine_id: machineId,
                voip_username: voipUsername,
            })
        ).catch((error) => {
            console.error("[RocersaPhone] machine registration heartbeat failed:", error);
        });
    },
});

// Keep the route check reachable for debugging/tests without an import cycle.
export { isPhoneRoute };
