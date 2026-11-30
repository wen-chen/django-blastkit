from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class BlastkitConfig(AppConfig):
    name = "blastkit"
    verbose_name = _("BLAST")
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self) -> None:
        from . import checks  # noqa: F401  (registers system checks)
