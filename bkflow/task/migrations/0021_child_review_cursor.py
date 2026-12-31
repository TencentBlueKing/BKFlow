from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("task", "0020_task_node_event"),
    ]

    operations = [
        migrations.CreateModel(
            name="ChildReviewCursor",
            fields=[
                ("module", models.CharField(max_length=128, primary_key=True, serialize=False)),
                ("last_id", models.BigIntegerField(default=0)),
                ("upper_id", models.BigIntegerField(default=0)),
            ],
        ),
    ]
