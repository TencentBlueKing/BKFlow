from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('permission', '0007_auto_20260909_1521'),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name='token',
            name='perm_tok_s_u_g_exp_idx',
        ),
        migrations.AddField(
            model_name='token',
            name='tenant_id',
            field=models.CharField(max_length=32, null=True, verbose_name='租户ID'),
        ),
        migrations.AddIndex(
            model_name='token',
            index=models.Index(fields=['space_id', 'tenant_id', 'user', 'grant_set_hash', 'expired_time'], name='perm_tok_s_t_u_g_exp_idx'),
        ),
    ]
