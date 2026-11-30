from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("blast/", include("blastkit.urls")),
    path("", RedirectView.as_view(url="/blast/", permanent=False)),
]
