// Swiggy-style light map look shared by every map in the web app and staff/customer apps.
// OpenStreetMap tiles, softened to a light grey Swiggy-like look by the .leaflet-tile-pane filter in index.css.
export const LIGHT_TILES = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
export const LIGHT_ATTR = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
export const ROUTE_COLOR = "#FC8019";

export const GOOGLE_LIGHT_STYLE = [
  { elementType: "geometry", stylers: [{ color: "#f2f2f4" }] },
  { elementType: "labels.text.fill", stylers: [{ color: "#6b6b75" }] },
  { elementType: "labels.text.stroke", stylers: [{ color: "#ffffff" }] },
  { featureType: "poi", elementType: "labels.icon", stylers: [{ saturation: -100 }, { lightness: 30 }] },
  { featureType: "poi.business", stylers: [{ visibility: "off" }] },
  { featureType: "poi.park", elementType: "geometry", stylers: [{ color: "#dcefd9" }] },
  { featureType: "road", elementType: "geometry", stylers: [{ color: "#ffffff" }] },
  { featureType: "road", elementType: "geometry.stroke", stylers: [{ color: "#e1e1e6" }] },
  { featureType: "road.highway", elementType: "geometry", stylers: [{ color: "#ffffff" }] },
  { featureType: "road.highway", elementType: "geometry.stroke", stylers: [{ color: "#d6d6dc" }] },
  { featureType: "transit", stylers: [{ visibility: "off" }] },
  { featureType: "water", elementType: "geometry", stylers: [{ color: "#cfe3f2" }] },
];
