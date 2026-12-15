import { MapModel } from "@web_map/map_view/map_model";

export class DeliveryMapModel extends MapModel {
    getYard(metaData = this.metaData) {
        const context = metaData.context || {};
        const hasCoordinates =
            context.delivery_yard_lat !== undefined &&
            context.delivery_yard_lat !== null &&
            context.delivery_yard_lat !== "" &&
            context.delivery_yard_lng !== undefined &&
            context.delivery_yard_lng !== null &&
            context.delivery_yard_lng !== "";
        if (!hasCoordinates) {
            return null;
        }
        const lat = Number(context.delivery_yard_lat);
        const lng = Number(context.delivery_yard_lng);
        if (!Number.isFinite(lat) || !Number.isFinite(lng)) {
            return null;
        }
        return {
            lat,
            lng,
            name: context.delivery_yard_name || "Yard",
            address: context.delivery_yard_address || "",
        };
    }

    async _fetchData(metaData) {
        const data = await super._fetchData(metaData);
        data.yard = this.getYard(metaData);
        return data;
    }

    _locatedRecords(data) {
        return data.records.filter(
            (record) =>
                record.partner &&
                record.partner.partner_latitude &&
                record.partner.partner_longitude
        );
    }

    _maxBoxAPI(metaData, data) {
        const promises = [];
        for (const partner of Object.values(data.partners)) {
            if (
                partner.contact_address_complete &&
                (!partner.partner_latitude || !partner.partner_longitude)
            ) {
                promises.push(
                    this._fetchCoordinatesFromAddressMB(metaData, data, partner).then(
                        (coordinates) => {
                            if (coordinates.features.length) {
                                partner.partner_longitude = parseFloat(
                                    coordinates.features[0].geometry.coordinates[0]
                                );
                                partner.partner_latitude = parseFloat(
                                    coordinates.features[0].geometry.coordinates[1]
                                );
                                data.partnerToCache.push(partner);
                            }
                        }
                    )
                );
            } else if (!this._checkCoordinatesValidity(partner)) {
                partner.partner_latitude = undefined;
                partner.partner_longitude = undefined;
            }
        }
        return Promise.all(promises).then(() => {
            data.routes = [];
            data.routeSummary = null;
            const yard = data.yard || this.getYard(metaData);
            const requiredRecords = yard ? 1 : 2;
            if (
                data.numberOfLocatedRecords >= requiredRecords &&
                metaData.routing &&
                !data.groupByKey
            ) {
                return this._fetchRoute(metaData, data).then((routeResult) => {
                    if (routeResult.routes && routeResult.routes.length) {
                        data.routes = routeResult.routes;
                        const route = routeResult.routes[0];
                        data.routeSummary = {
                            duration: route.duration,
                            distance: route.distance,
                        };
                    } else if (routeResult.message) {
                        data.routingError = this._getErrorMessage(routeResult.message);
                    }
                });
            }
            return Promise.resolve();
        });
    }

    _fetchRoute(metaData, data) {
        const yard = data.yard || this.getYard(metaData);
        const coordinates = [];
        if (yard) {
            coordinates.push(`${yard.lng},${yard.lat}`);
        }
        for (const record of this._locatedRecords(data)) {
            coordinates.push(
                `${record.partner.partner_longitude},${record.partner.partner_latitude}`
            );
        }
        if (yard) {
            coordinates.push(`${yard.lng},${yard.lat}`);
        }
        if (coordinates.length < 2) {
            return Promise.resolve({ routes: [] });
        }
        const address = encodeURIComponent(coordinates.join(";"));
        const token = metaData.mapBoxToken;
        const encodedUrl = `https://api.mapbox.com/directions/v5/mapbox/driving/${address}?access_token=${token}&steps=true&geometries=geojson`;
        return this.http.get(encodedUrl);
    }
}
