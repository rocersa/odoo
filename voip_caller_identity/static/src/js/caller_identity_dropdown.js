/** @odoo-module */

import { Component, useState } from "@odoo/owl";
import { useService } from "@web/core/utils/hooks";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { DropdownItem } from "@web/core/dropdown/dropdown_item";

export class CallerIdentityDropdown extends Component {
    static template = "voip_caller_identity.CallerIdentityDropdown";
    static components = { Dropdown, DropdownItem };
    static props = {
        compact: { type: Boolean, optional: true },
    };

    setup() {
        this.callerIdentityService = useService("voip_caller_identity");
        this.callerState = useState(this.callerIdentityService.state);
    }

    get identities() {
        return this.callerState.identities;
    }

    get selectedIdentity() {
        const selectedId = this.callerState.selectedIdentityId;
        return this.identities.find((identity) => identity.id === selectedId) || null;
    }

    get selectedLabel() {
        const identity = this.selectedIdentity;
        if (!identity) {
            return "Select Caller ID";
        }
        if (this.props.compact) {
            return identity.country_code
                ? `${identity.country_code} ${identity.name}`
                : identity.name;
        }
        return `${identity.name} (${identity.phone_number})`;
    }

    get hasIdentities() {
        return this.identities.length > 0;
    }

    onSelectIdentity(identityId) {
        this.callerIdentityService.selectIdentity(identityId);
    }
}
