import { useEffect, useState } from "react";
import {
  CircleMarker,
  MapContainer,
  Polyline,
  Popup,
  Rectangle,
  TileLayer,
  useMap,
} from "react-leaflet";

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

// The order matters: the heatmap sends 0 for LOW up to 4 for NO_TRAVEL
const COLORS = {
  LOW: "#16a34a",
  MODERATE: "#eab308",
  HIGH: "#f97316",
  SEVERE: "#dc2626",
  NO_TRAVEL: "#581c87",
};

// Sends JSON to Django and returns its reply, or throws a readable error
async function postJson(path, body) {
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error("Cannot reach the server. Check that the backend is running.");
  }

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = data.error || Object.values(data).flat().join(" ");
    throw new Error(message || "Something went wrong. Please try again.");
  }
  return data;
}

// Downloads the hourly forecasts the server asked for, 100 places per request.
// This runs in the browser so each user has their own Open-Meteo free limit;
// on a shared host like Render the server's limit is used up by other apps.
async function fetchWeather({ places, start, end }) {
  const batches = [];
  for (let i = 0; i < places.length; i += 100) {
    batches.push(places.slice(i, i + 100));
  }

  const replies = await Promise.all(
    batches.map(async (batch) => {
      const params = new URLSearchParams({
        latitude: batch.map((place) => place.split(",")[0]).join(","),
        longitude: batch.map((place) => place.split(",")[1]).join(","),
        hourly: "wind_speed_10m,rain,showers,snowfall",
        wind_speed_unit: "mph",
        precipitation_unit: "inch",
        timeformat: "unixtime",
        start_hour: start,
        end_hour: end,
      });

      let response;
      try {
        response = await fetch(`https://api.open-meteo.com/v1/forecast?${params}`);
      } catch {
        throw new Error("The weather service is not responding. Please try again in a moment.");
      }
      if (response.status === 429) {
        throw new Error("The weather service is busy. Please wait a minute and try again.");
      }
      if (!response.ok) {
        throw new Error("The weather service is having problems. Please try again later.");
      }

      const data = await response.json();
      return Array.isArray(data) ? data : [data]; // one place gives one object, not a list
    }),
  );

  const forecasts = {};
  batches.forEach((batch, b) => {
    batch.forEach((place, i) => {
      forecasts[place] = replies[b][i].hourly;
    });
  });
  return forecasts;
}

// Plans a trip in three steps: routes from Django, weather from Open-Meteo, risk from Django
async function planTrip(values) {
  const found = await postJson("/api/routes/", values);
  const forecasts = await fetchWeather(found.weather);
  return postJson("/api/trips/", { ...values, routes: found.routes, forecasts });
}

// Zooms the map so the whole route is visible
function FitRoute({ path }) {
  const map = useMap();

  useEffect(() => {
    if (path) map.fitBounds(path);
  }, [map, path]);

  return null;
}

// Coloured squares showing the risk at the chosen hour
function Heatmap({ data, hour }) {
  const half = data.cell / 2;
  const colors = Object.values(COLORS);

  return data.cells.map(({ lat, lon, levels }) => {
    const level = levels[hour];
    if (level < 0) return null; // no forecast for this hour

    return (
      <Rectangle
        key={`${lat},${lon}`}
        interactive={false}
        bounds={[
          [lat - half, lon - half],
          [lat + half, lon + half],
        ]}
        pathOptions={{
          stroke: false,
          fillColor: colors[level],
          fillOpacity: level === 0 ? 0.15 : 0.45,
        }}
      />
    );
  });
}

function TripForm({ loading, onSubmit }) {
  function handleSubmit(event) {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.target));
    onSubmit(values);
  }

  return (
    <form onSubmit={handleSubmit}>
      <label>
        Origin
        <input name="origin" required />
      </label>
      <label>
        Destination
        <input name="destination" required />
      </label>
      <label>
        Departure (your local time)
        <input name="departure" type="datetime-local" required />
      </label>
      <label>
        Load weight (lb)
        <input name="load_lb" type="number" min="0" max="80000" required />
      </label>
      <label>
        Sample every
        <select name="interval" defaultValue="25">
          <option value="10">10 miles</option>
          <option value="25">25 miles</option>
          <option value="50">50 miles</option>
        </select>
      </label>
      <button disabled={loading}>{loading ? "Planning…" : "Plan trip"}</button>
    </form>
  );
}

function HourSlider({ departure, hour, onChange }) {
  const time = new Date(departure.getTime() + hour * 60 * 60 * 1000);

  return (
    <label>
      Heatmap: departure + {hour} h ({time.toLocaleString()})
      <input
        type="range"
        min="0"
        max="48"
        value={hour}
        onChange={(e) => onChange(Number(e.target.value))}
      />
    </label>
  );
}

function Legend() {
  return (
    <p className="legend">
      {Object.entries(COLORS).map(([name, color]) => (
        <span key={name} style={{ borderColor: color }}>
          {name}
        </span>
      ))}
    </p>
  );
}

function RouteCard({ route, number, isSelected, isRecommended, onClick }) {
  const { summary } = route;

  return (
    <button className={isSelected ? "card active" : "card"} onClick={onClick}>
      <strong>
        Route {number}
        {isRecommended && " (recommended)"}
      </strong>
      <div>
        {route.miles} mi, {summary.duration_hours} h
      </div>
      <div>
        Worst: {summary.worst_level}, average risk: {summary.average_risk}
      </div>
      <div>
        Severe {summary.miles_by_level.SEVERE} mi, High{" "}
        {summary.miles_by_level.HIGH} mi
      </div>
    </button>
  );
}

function Checkpoint({ point }) {
  return (
    <CircleMarker
      center={[point.lat, point.lon]}
      radius={6}
      pathOptions={{ color: COLORS[point.level], fillOpacity: 0.9 }}
    >
      <Popup>
        Mile {point.mile}: {point.level}
        <br />
        ETA {new Date(point.eta).toLocaleString()}
        <br />
        Wind {point.wind} mph, rain {point.rain} in/hr, snow {point.snow} in/hr
      </Popup>
    </CircleMarker>
  );
}

export default function App() {
  const [result, setResult] = useState(null);
  const [departure, setDeparture] = useState(null);
  const [selected, setSelected] = useState(0);
  const [hour, setHour] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(values) {
    const departureTime = new Date(values.departure);

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const data = await planTrip({
        ...values,
        departure: departureTime.toISOString(),
      });
      setDeparture(departureTime);
      setSelected(0);
      setHour(0);
      setResult(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  const route = result?.routes[selected];

  return (
    <main>
      <aside>
        <TripForm loading={loading} onSubmit={handleSubmit} />
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}

        {result && (
          <>
            <HourSlider departure={departure} hour={hour} onChange={setHour} />
            <Legend />
            {result.warnings.map((warning) => (
              <p key={warning}>{warning}</p>
            ))}
            {result.routes.map((item, index) => (
              <RouteCard
                key={index}
                route={item}
                number={index + 1}
                isSelected={index === selected}
                isRecommended={index === result.recommended}
                onClick={() => setSelected(index)}
              />
            ))}
          </>
        )}
      </aside>

      <MapContainer className="map" center={[39, -96]} zoom={4} preferCanvas>
        <TileLayer
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
          attribution="&copy; OpenStreetMap contributors"
        />
        <FitRoute path={route?.path} />

        {result && <Heatmap data={result.heatmap} hour={hour} />}

        {result?.routes.map((item, index) => (
          <Polyline
            key={index}
            positions={item.path}
            eventHandlers={{ click: () => setSelected(index) }}
            pathOptions={
              index === selected
                ? { color: "#2563eb", weight: 5 }
                : { color: "#64748b", weight: 3 }
            }
          />
        ))}

        {route?.checkpoints.map((point) => (
          <Checkpoint key={`${selected}-${point.mile}`} point={point} />
        ))}
      </MapContainer>
    </main>
  );
}
