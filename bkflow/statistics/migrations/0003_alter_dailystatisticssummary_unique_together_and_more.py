from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('statistics', '0002_auto_20260421_1127'),
    ]

    operations = [
        migrations.AlterUniqueTogether(
            name='dailystatisticssummary',
            unique_together=set(),
        ),
        migrations.AlterUniqueTogether(
            name='pluginexecutionsummary',
            unique_together=set(),
        ),
        migrations.AddField(
            model_name='dailystatisticssummary',
            name='tenant_id',
            field=models.CharField(max_length=32, null=True, verbose_name='租户ID'),
        ),
        migrations.AddField(
            model_name='pluginexecutionsummary',
            name='tenant_id',
            field=models.CharField(max_length=32, null=True, verbose_name='租户ID'),
        ),
        migrations.AddField(
            model_name='taskflowexecutednodestatistics',
            name='tenant_id',
            field=models.CharField(max_length=32, null=True, verbose_name='租户ID'),
        ),
        migrations.AddField(
            model_name='taskflowstatistics',
            name='tenant_id',
            field=models.CharField(max_length=32, null=True, verbose_name='租户ID'),
        ),
        migrations.AddField(
            model_name='templatenodestatistics',
            name='tenant_id',
            field=models.CharField(max_length=32, null=True, verbose_name='租户ID'),
        ),
        migrations.AddField(
            model_name='templatestatistics',
            name='tenant_id',
            field=models.CharField(max_length=32, null=True, verbose_name='租户ID'),
        ),
        migrations.AlterUniqueTogether(
            name='dailystatisticssummary',
            unique_together={('date', 'space_id', 'tenant_id', 'scope_type', 'scope_value')},
        ),
        migrations.AlterUniqueTogether(
            name='pluginexecutionsummary',
            unique_together={('period_type', 'period_start', 'space_id', 'tenant_id', 'plugin_source', 'component_code', 'version')},
        ),
    ]
