from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="MCPAuditLog",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("tool_name", models.CharField(db_index=True, max_length=100)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("create", "Create"),
                            ("update", "Update"),
                            ("append", "Append"),
                            ("publish", "Publish"),
                            ("unpublish", "Unpublish"),
                            ("delete", "Delete"),
                            ("other", "Other"),
                        ],
                        db_index=True,
                        default="other",
                        max_length=20,
                    ),
                ),
                ("entity_type", models.CharField(db_index=True, default="other", max_length=50)),
                ("entity_id", models.CharField(blank=True, db_index=True, default="", max_length=100)),
                ("entity_slug", models.CharField(blank=True, db_index=True, default="", max_length=255)),
                ("entity_name", models.CharField(blank=True, default="", max_length=255)),
                (
                    "status",
                    models.CharField(
                        choices=[("success", "Success"), ("error", "Error")],
                        db_index=True,
                        default="success",
                        max_length=20,
                    ),
                ),
                ("summary", models.TextField(blank=True, default="")),
                ("arguments", models.JSONField(blank=True, default=dict)),
                ("before_snapshot", models.JSONField(blank=True, default=dict, null=True)),
                ("after_snapshot", models.JSONField(blank=True, default=dict, null=True)),
                ("error_message", models.TextField(blank=True, default="")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
            ],
            options={
                "verbose_name": "MCP Audit Log",
                "verbose_name_plural": "MCP Audit Logs",
                "ordering": ["-created_at"],
            },
        ),
    ]
