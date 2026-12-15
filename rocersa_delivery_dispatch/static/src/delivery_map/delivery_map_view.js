import { registry } from "@web/core/registry";
import { mapView } from "@web_map/map_view/map_view";
import { DeliveryMapModel } from "./delivery_map_model";
import { DeliveryMapRenderer } from "./delivery_map_renderer";

export const deliveryRouteMapView = {
    ...mapView,
    Model: DeliveryMapModel,
    Renderer: DeliveryMapRenderer,
};

registry.category("views").add("rocersa_delivery_route_map", deliveryRouteMapView);
