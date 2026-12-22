/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { CallService } from "@voip/core/call_service";
import { Session } from "@voip/core/session";
import { UserAgent } from "@voip/core/user_agent_service";

// Page -> desktop shell window events. The Electron preload listens for these
// DOM events and forwards them over IPC; the shell restores/shows the window
// and raises it to the front on an incoming call. The events are dispatched on
// window in the page world so the preload's isolated world still sees them.

export const PHONE_EVENTS = {
    incoming: "rocersa-phone:incoming-call",
    accepted: "rocersa-phone:call-accepted",
    ended: "rocersa-phone:call-ended",
    registered: "rocersa-phone:registered",
};

export function emitPhoneEvent(name, detail = {}) {
    if (typeof window === "undefined" || typeof window.dispatchEvent !== "function") {
        return;
    }
    try {
        // JSON string crosses the contextIsolation boundary into preload.
        window.dispatchEvent(new CustomEvent(name, { detail: JSON.stringify(detail) }));
    } catch (error) {
        console.warn("[RocersaPhone] could not emit window event", name, error);
    }
}

function callPayload(call) {
    return {
        callId: call?.id ?? null,
        phoneNumber: call?.phone_number || "",
        direction: call?.direction || "",
        state: call?.state || "",
        partnerName: call?.partner_id?.display_name || call?.partner_id?.name || "",
    };
}

patch(CallService.prototype, {
    async start(call) {
        if (call) {
            call._rocersaEnded = false;
        }
        const result = await super.start(...arguments);
        emitPhoneEvent(PHONE_EVENTS.accepted, callPayload(call));
        return result;
    },
    async end(call, options) {
        if (call) {
            call._rocersaEnded = true;
        }
        const result = await super.end(...arguments);
        emitPhoneEvent(PHONE_EVENTS.ended, { ...callPayload(call), state: "terminated" });
        return result;
    },
    async miss(call) {
        if (call) {
            call._rocersaEnded = true;
        }
        const result = await super.miss(...arguments);
        emitPhoneEvent(PHONE_EVENTS.ended, { ...callPayload(call), state: "missed" });
        return result;
    },
    async reject(call) {
        if (call) {
            call._rocersaEnded = true;
        }
        const result = await super.reject(...arguments);
        emitPhoneEvent(PHONE_EVENTS.ended, { ...callPayload(call), state: "rejected" });
        return result;
    },
    async abort(call) {
        if (call) {
            call._rocersaEnded = true;
        }
        const result = await super.abort(...arguments);
        emitPhoneEvent(PHONE_EVENTS.ended, { ...callPayload(call), state: "aborted" });
        return result;
    },
});

patch(UserAgent.prototype, {
    async _onIncomingInvitation(inviteSession) {
        const result = await super._onIncomingInvitation(...arguments);
        if (this.hasCallInvitation && this.activeSession?.call && !this.activeSession.call._rocersaRang) {
            this.activeSession.call._rocersaRang = true;
            emitPhoneEvent(PHONE_EVENTS.incoming, callPayload(this.activeSession.call));
        }
        return result;
    },
});

patch(Session.prototype, {
    _onSessionTerminated() {
        super._onSessionTerminated(...arguments);
        const call = this.call;
        if (!call || call._rocersaEnded || call.state !== "calling") {
            return;
        }
        if (call.direction === "incoming") {
            this.callService.miss(call);
        } else {
            this.callService.abort(call);
        }
    },
});
