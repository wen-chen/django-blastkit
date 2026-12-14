"""URLs of the ``django-blastkit serve`` site: blastkit at the root."""

from django.urls import include, path

urlpatterns = [path("", include("blastkit.urls"))]
