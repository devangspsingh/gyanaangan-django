from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("courses", "0029_add_restricted_management_to_contentmanagementpermission"),
    ]

    operations = [
        migrations.AddField(
            model_name="resource",
            name="exam_type",
            field=models.CharField(
                blank=True,
                choices=[("semester", "Semester"), ("sessional", "Sessional")],
                db_index=True,
                help_text="PYQ exam category: Semester or Sessional (applicable when resource_type is PYQ)",
                max_length=20,
                null=True,
            ),
        ),
    ]
