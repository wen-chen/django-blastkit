from django.urls import include, path

urlpatterns = [path("blast/", include("blastkit.urls"))]
