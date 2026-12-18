from django.urls import path
from routing.views import plan_trip

urlpatterns = [path("api/trips/", plan_trip)]
