/** @odoo-module */

import { patch } from "@web/core/utils/patch";
import { InCallView } from "@voip/softphone/in_call_view";
import { CallInvitation } from "@voip/softphone/call_invitation";
import { CallSummary } from "@voip/softphone/call_summary";
import { History } from "@voip/softphone/history";
import { AddressBook } from "@voip/softphone/address_book";
import { Keypad } from "@voip/softphone/keypad";
import { Agenda } from "@voip/softphone/agenda";
import { isPhoneShell } from "./phone_route_guard";
import "./open_contact_action";

function partnerIdOf(partner) {
    if (!partner) {
        return null;
    }
    return typeof partner === "object" ? partner.id : partner;
}

function contactUrl(partner, phoneNumber) {
    const origin = window.location.origin;
    const partnerId = partnerIdOf(partner);
    if (partnerId) {
        return `${origin}/odoo/contacts/${partnerId}`;
    }
    let url = `${origin}/odoo/action-voip_caller_identity.open_contact`;
    if (phoneNumber) {
        url += `?phone=${encodeURIComponent("tel:" + phoneNumber)}`;
    }
    return url;
}

function openContactInBrowser(partner, phoneNumber) {
    window.open(contactUrl(partner, phoneNumber), "_blank");
}

patch(InCallView.prototype, {
    onClickContact() {
        if (!isPhoneShell()) {
            return super.onClickContact(...arguments);
        }
        const call = this.props.call;
        openContactInBrowser(call?.partner_id, call?.phone_number);
    },
});

patch(CallInvitation.prototype, {
    onClickContact() {
        if (!isPhoneShell()) {
            return super.onClickContact(...arguments);
        }
        const call = this.props.call;
        openContactInBrowser(call?.partner_id, call?.phone_number);
    },
});

patch(CallSummary.prototype, {
    onClickContact() {
        if (!isPhoneShell()) {
            return super.onClickContact(...arguments);
        }
        const call = this.call;
        openContactInBrowser(call?.partner_id, call?.phone_number);
    },
});

patch(History.prototype, {
    onClickContact(call) {
        if (!isPhoneShell()) {
            return super.onClickContact(...arguments);
        }
        openContactInBrowser(call?.partner_id, call?.phone_number);
    },
});

patch(AddressBook.prototype, {
    onClickContact(contact) {
        if (!isPhoneShell()) {
            return super.onClickContact(...arguments);
        }
        openContactInBrowser(contact);
    },
    openPartnerForm() {
        if (!isPhoneShell()) {
            return super.openPartnerForm(...arguments);
        }
        openContactInBrowser(null);
    },
});

patch(Keypad.prototype, {
    onClickContact(contact) {
        if (!isPhoneShell()) {
            return super.onClickContact(...arguments);
        }
        openContactInBrowser(contact);
    },
});

patch(Agenda.prototype, {
    onClickContact(partnerId) {
        if (!isPhoneShell()) {
            return super.onClickContact(...arguments);
        }
        openContactInBrowser(partnerId);
    },
});
