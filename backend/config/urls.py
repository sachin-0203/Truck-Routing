from django.urls import path
from routing.views import find_routes, plan_trip

urlpatterns = [
    path("api/routes/", find_routes),  # step 1
    path("api/trips/", plan_trip),  # step 2
]
