import { renderToString } from "@web/core/utils/render";
import { MapRenderer } from "@web_map/map_view/map_renderer";

export class DeliveryMapRenderer extends MapRenderer {
    static template = "web_map.MapRenderer";
    static subTemplates = {
        ...MapRenderer.subTemplates,
        PinListContainer: "rocersa_delivery.MapRenderer.PinListContainer",
    };

    get yard() {
        return this.props.model.data.yard || null;
    }

    get routeSummary() {
        return this.props.model.data.routeSummary || null;
    }

    formatDuration(seconds) {
        if (seconds === undefined || seconds === null || !Number.isFinite(Number(seconds))) {
            return "";
        }
        const totalMinutes = Math.round(Number(seconds) / 60);
        const hours = Math.floor(totalMinutes / 60);
        const minutes = totalMinutes % 60;
        if (hours && minutes) {
            return `${hours} h ${minutes} min`;
        }
        if (hours) {
            return `${hours} h`;
        }
        return `${minutes} min`;
    }

    formatDistance(meters) {
        if (meters === undefined || meters === null || !Number.isFinite(Number(meters))) {
            return "";
        }
        const value = Number(meters);
        if (value >= 1000) {
            return `${(value / 1000).toFixed(1)} km`;
        }
        return `${Math.round(value)} m`;
    }

    addMarkers() {
        super.addMarkers();
        const yard = this.yard;
        if (!yard || !yard.lat || !yard.lng) {
            return;
        }
        const iconInfo = {
            className: "o-map-renderer--marker o_delivery_yard_marker",
            html: renderToString("web_map.marker", {
                color: "#2e7d32",
                count: 0,
                isMulti: false,
                number: false,
                numbering: false,
            }),
        };
        const marker = L.marker([yard.lat, yard.lng], { icon: L.divIcon(iconInfo) });
        const label = yard.address || yard.name;
        if (label) {
            marker.bindTooltip(label);
        }
        marker.addTo(this.leafletMap);
        this.markers.push(marker);
    }

    getLatLng() {
        const bounds = super.getLatLng();
        const yard = this.yard;
        if (yard && yard.lat && yard.lng) {
            const point = L.latLng(yard.lat, yard.lng);
            return bounds ? bounds.extend(point) : L.latLngBounds([point]);
        }
        return bounds;
    }

    get googleMapUrl() {
        const yard = this.yard;
        const records = this.props.model.data.records.filter(
            ({ partner }) => partner && partner.contact_address_complete
        );
        if (yard && records.length) {
            const addresses = [];
            for (const { partner } of records) {
                const address = encodeURIComponent(partner.contact_address_complete);
                if (!addresses.includes(address)) {
                    addresses.push(address);
                }
            }
            const yardAddress = encodeURIComponent(yard.address || yard.name);
            let url = `https://www.google.com/maps/dir/?api=1&origin=${yardAddress}&destination=${yardAddress}`;
            if (addresses.length) {
                url += `&waypoints=${addresses.join("|")}`;
            }
            return `${url}&travelmode=driving`;
        }
        return super.googleMapUrl;
    }
}
