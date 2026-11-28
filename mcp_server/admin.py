from django.contrib import admin
from .models import MCPAuditLog


@admin.register(MCPAuditLog)
class MCPAuditLogAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "tool_name",
        "action",
        "entity_type",
        "entity_name",
        "entity_slug",
        "status",
    )
    list_filter = ("status", "action", "entity_type", "tool_name", "created_at")
    search_fields = (
        "tool_name",
        "entity_id",
        "entity_slug",
        "entity_name",
        "summary",
        "error_message",
    )
    readonly_fields = (
        "created_at",
        "tool_name",
        "action",
        "entity_type",
        "entity_id",
        "entity_slug",
        "entity_name",
        "status",
        "summary",
        "arguments",
        "before_snapshot",
        "after_snapshot",
        "error_message",
    )
    date_hierarchy = "created_at"
    ordering = ("-created_at",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
