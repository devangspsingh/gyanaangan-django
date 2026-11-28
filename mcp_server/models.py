from django.db import models


class MCPAuditLog(models.Model):
    ACTION_CHOICES = [
        ("create", "Create"),
        ("update", "Update"),
        ("append", "Append"),
        ("publish", "Publish"),
        ("unpublish", "Unpublish"),
        ("delete", "Delete"),
        ("other", "Other"),
    ]
    STATUS_CHOICES = [
        ("success", "Success"),
        ("error", "Error"),
    ]

    tool_name = models.CharField(max_length=100, db_index=True)
    action = models.CharField(max_length=20, choices=ACTION_CHOICES, default="other", db_index=True)
    entity_type = models.CharField(max_length=50, default="other", db_index=True)
    entity_id = models.CharField(max_length=100, blank=True, default="", db_index=True)
    entity_slug = models.CharField(max_length=255, blank=True, default="", db_index=True)
    entity_name = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="success", db_index=True)
    summary = models.TextField(blank=True, default="")
    arguments = models.JSONField(default=dict, blank=True)
    before_snapshot = models.JSONField(default=dict, blank=True, null=True)
    after_snapshot = models.JSONField(default=dict, blank=True, null=True)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "MCP Audit Log"
        verbose_name_plural = "MCP Audit Logs"

    def __str__(self):
        target = self.entity_slug or self.entity_id or self.entity_name or "-"
        return f"[{self.status.upper()}] {self.tool_name} ({self.entity_type}: {target})"
