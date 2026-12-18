Weather-Aware Truck Routing
Run

Backend (Python 3.12+), from backend/:

pip install -r requirements.txt
DEBUG=1 TOMTOM_API_KEY=your-key python manage.py runserver

Frontend, from frontend/:

npm install
npm run dev

Tests, from backend/: DEBUG=1 ALLOWED_HOSTS=testserver python manage.py test

Deploy settings

Backend: SECRET_KEY, TOMTOM_API_KEY, ALLOWED_HOSTS, CORS_ORIGINS. Start with gunicorn config.wsgi. Frontend: VITE_API_URL (backend URL, set at build time).

Decisions and assumptions
A value on a shared band boundary takes the higher risk. No Travel rain and snow start above 1.00 and 3.0.
No Travel miles are ranked first, ahead of Severe miles.
A segment takes the worse level of its two checkpoints.
ETAs assume a constant average speed and no rest stops.
Truck gross weight sent to TomTom is load plus 35,000 lb.
Departure is entered in the browser's time zone.
Wind is sustained speed at 10 m; gusts are not used.
Heatmap hour 0 is the departure time. It covers 0.5 degree cells along the routes.
Forecasts are cached in memory for 30 minutes.
To do
Guarantee 3 routes when TomTom returns fewer
Geocoding cache
Deployment