from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('email_intelligence', '0003_emailrecord_retrieved_policy_context'),
    ]

    operations = [
        migrations.AddField(
            model_name='emailrecord',
            name='processing_token',
            field=models.UUIDField(blank=True, editable=False, null=True),
        ),
        migrations.AddField(
            model_name='emailrecord',
            name='processing_heartbeat_at',
            field=models.DateTimeField(blank=True, editable=False, null=True),
        ),
    ]
