from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from .models import Job


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "status",
        "program",
        "database_key",
        "query_count",
        "query_length",
        "created_at",
        "duration",
    )
    list_filter = ("status", "program", "database_key", "created_at")
    search_fields = ("id", "error_message")
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in self.model._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description=_("duration (s)"))
    def duration(self, obj):
        elapsed = obj.elapsed
        return f"{elapsed:.1f}" if elapsed is not None else "-"
