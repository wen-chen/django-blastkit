from django.urls import path

from . import views

app_name = "blastkit"

urlpatterns = [
    path("", views.search, name="search"),
    path("job/<uuid:job_id>/", views.job, name="job"),
    path("job/<uuid:job_id>/status.json", views.job_status, name="job_status"),
    path("job/<uuid:job_id>/download/<str:fmt>/", views.download, name="download"),
]
