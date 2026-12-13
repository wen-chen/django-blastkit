from django.urls import path

from . import views

app_name = "blastkit"

urlpatterns = [
    path("", views.search, name="search"),
    path("job/<uuid:job_id>/", views.job, name="job"),
    path("job/<uuid:job_id>/status.json", views.job_status, name="job_status"),
    path("job/<uuid:job_id>/download/<str:fmt>/", views.download, name="download"),
    path("job/<uuid:job_id>/report.json", views.job_report, name="job_report"),
    path(
        "job/<uuid:job_id>/alignments/<int:query>.json",
        views.job_alignments,
        name="job_alignments",
    ),
    path(
        "job/<uuid:job_id>/sequences/<str:kind>/",
        views.sequences,
        name="sequences",
    ),
    path(
        "job/<uuid:job_id>/sequence/<int:query>/<int:hit>/",
        views.sequence,
        name="sequence",
    ),
    path("job/<uuid:job_id>/alignment-fasta/", views.alignment_fasta, name="alignment_fasta"),
]
