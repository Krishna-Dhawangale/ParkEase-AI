
export interface PlaceSuggestion {
    id: string | number;
    name: string;
    address: string;
    lat: number;
    lng: number;
    city?: string;
    state?: string;
    postcode?: string;
    street?: string;
}

export interface ReverseGeocodeResult {
    name: string;
    address: string;
}

export interface DrivingStep {
    instruction: string;
    roadName: string;
    distanceMeters: number;
    durationSeconds: number;
    maneuverType: string;
    modifier?: string;
    location: [number, number]; // [lat, lng]
}

export interface DrivingRoute {
    coordinates: [number, number][]; // [latitude, longitude]
    distanceKm: number;
    durationMinutes: number;
    steps?: DrivingStep[];
}

const PHOTON_URL = 'https://photon.komoot.io/api/';
const NOMINATIM_URL = 'https://nominatim.openstreetmap.org/reverse';
const OSRM_URL = 'https://router.project-osrm.org/route/v1/driving';

function formatAddress(properties: Record<string, any>): string {
    return [
        properties.name,
        properties.street,
        properties.district,
        properties.city || properties.town || properties.village,
        properties.state,
        properties.postcode,
        properties.country,
    ]
        .filter(Boolean)
        .filter((value, index, array) => array.indexOf(value) === index)
        .join(', ');
}

// 1. Place search autocomplete using Photon
export async function searchPlaces(
    query: string,
    bias?: { lat: number; lon: number },
    limit = 5
): Promise<PlaceSuggestion[]> {
    if (!query.trim()) return [];

    const params = new URLSearchParams({
        q: query.trim(),
        limit: String(limit),
    });

    if (bias) {
        params.set('lat', String(bias.lat));
        params.set('lon', String(bias.lon));
    }

    const response = await fetch(`${PHOTON_URL}?${params}`);

    if (!response.ok) {
        throw new Error('Unable to search places');
    }

    const data = await response.json();

    return (data.features || []).map((feature: any) => {
        const [lng, lat] = feature.geometry.coordinates;
        const properties = feature.properties || {};

        return {
            id: properties.osm_id ?? `${lat},${lng}`,
            name:
                properties.name ||
                properties.city ||
                properties.town ||
                properties.village ||
                'Unknown place',
            address: formatAddress(properties),
            lat,
            lng,
            city: properties.city || properties.town || properties.village || properties.county || '',
            state: properties.state || '',
            postcode: properties.postcode || '',
            street: [properties.name, properties.street].filter(Boolean).join(', '),
        };
    });
}

// 2. Reverse geocoding using Nominatim
export async function reverseGeocode(
    lat: number,
    lng: number
): Promise<ReverseGeocodeResult> {
    const params = new URLSearchParams({
        format: 'jsonv2',
        lat: String(lat),
        lon: String(lng),
        addressdetails: '1',
    });

    const response = await fetch(`${NOMINATIM_URL}?${params}`);

    if (!response.ok) {
        throw new Error('Unable to find your address');
    }

    const data = await response.json();
    const address = data.address || {};

    const locality =
        address.suburb ||
        address.neighbourhood ||
        address.city_district ||
        address.town ||
        address.city ||
        address.village ||
        address.county ||
        'Current Location';

    const city =
        address.city ||
        address.town ||
        address.village ||
        address.state_district ||
        '';

    return {
        name: city && city !== locality
            ? `${locality}, ${city}`
            : locality,
        address: data.display_name || 'Unknown location',
    };
}

// 3. Straight-line distance using Haversine formula
export function haversineDistance(
    lat1: number,
    lon1: number,
    lat2: number,
    lon2: number
): number {
    const toRadians = (degrees: number) => degrees * (Math.PI / 180);
    const earthRadiusKm = 6371;

    const dLat = toRadians(lat2 - lat1);
    const dLon = toRadians(lon2 - lon1);

    const a =
        Math.sin(dLat / 2) ** 2 +
        Math.cos(toRadians(lat1)) *
        Math.cos(toRadians(lat2)) *
        Math.sin(dLon / 2) ** 2;

    const c = 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));

    return earthRadiusKm * c;
}

// 4. Driving route using OSRM (with turn-by-turn steps)
function formatManeuverInstruction(step: any): string {
    const m = step.maneuver || {};
    const type = String(m.type || 'continue');
    const mod = String(m.modifier || '').replace(/_/g, ' ');
    const road = step.name ? ` onto ${step.name}` : '';
    if (type === 'depart') return `Head ${mod || 'forward'}${road}`;
    if (type === 'arrive') return 'Arrive at facility entrance';
    if (type === 'roundabout' || type === 'rotary') return `Take roundabout${road}`;
    if (type === 'turn' || type === 'end of road' || type === 'fork') {
        return `Turn ${mod || 'ahead'}${road}`.trim();
    }
    if (type === 'merge') return `Merge ${mod || 'ahead'}${road}`.trim();
    return `${mod ? `Keep ${mod}` : 'Continue straight'}${road}`.trim();
}

export async function getDrivingRoute(
    start: { lat: number; lng: number },
    end: { lat: number; lng: number }
): Promise<DrivingRoute> {
    const url =
        `${OSRM_URL}/` +
        `${start.lng},${start.lat};${end.lng},${end.lat}` +
        '?overview=full&geometries=geojson&steps=true';

    const response = await fetch(url);

    if (!response.ok) {
        throw new Error('Unable to calculate driving route');
    }

    const data = await response.json();

    if (data.code !== 'Ok' || !data.routes?.length) {
        throw new Error('No driving route found');
    }

    const route = data.routes[0];
    const legSteps = route.legs?.[0]?.steps || [];
    const steps: DrivingStep[] = legSteps.map((s: any) => ({
        instruction: formatManeuverInstruction(s),
        roadName: s.name || 'Unnamed road',
        distanceMeters: Number(s.distance || 0),
        durationSeconds: Number(s.duration || 0),
        maneuverType: String(s.maneuver?.type || 'continue'),
        modifier: s.maneuver?.modifier,
        location: Array.isArray(s.maneuver?.location)
            ? [Number(s.maneuver.location[1]), Number(s.maneuver.location[0])]
            : [start.lat, start.lng],
    }));

    return {
        coordinates: route.geometry.coordinates.map(
            ([lng, lat]: [number, number]) => [lat, lng]
        ),
        distanceKm: route.distance / 1000,
        durationMinutes: route.duration / 60,
        steps,
    };
}
