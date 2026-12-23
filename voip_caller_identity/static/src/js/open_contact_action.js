/** @odoo-module */

import { Component, onMounted } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class OpenContactAction extends Component {
    static template = "voip_caller_identity.OpenContactAction";
    static props = {
        action: Object,
        actionId: { type: Number, optional: true },
        className: { type: String, optional: true },
    };

    setup() {
        const action = useService("action");
        onMounted(() => {
            const params = this.props.action?.params || {};
            let phone = String(params.phone || params.default_phone || "");
            if (phone.startsWith("tel:")) {
                phone = phone.slice(4);
            }
            const partnerId = params.partner_id ? Number(params.partner_id) : null;
            const spec = {
                type: "ir.actions.act_window",
                res_model: "res.partner",
                views: [[false, "form"]],
                target: "current",
            };
            if (partnerId) {
                spec.res_id = partnerId;
            } else if (phone) {
                spec.context = { default_phone: phone };
            }
            action.doAction(spec, { clearBreadcrumbs: true });
        });
    }
}

registry.category("actions").add("voip_caller_identity.open_contact", OpenContactAction);
