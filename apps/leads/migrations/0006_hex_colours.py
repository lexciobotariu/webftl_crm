"""Lead statuses and labels take any colour (hex), like project labels. The six named colours become hex."""
import django.core.validators
from django.db import migrations, models

NAMED = {
    'zinc': '#a1a1aa', 'blue': '#38bdf8', 'violet': '#a78bfa', 'amber': '#fbbf24',
    'green': '#34d399', 'red': '#fb7185',
}
HEX = django.core.validators.RegexValidator('^#[0-9a-fA-F]{6}$', 'Pick a colour (#rrggbb).')


def to_hex(apps, schema_editor):
    for model in ('LeadStatus', 'LeadLabel'):
        Model = apps.get_model('leads', model)
        for name, value in NAMED.items():
            Model.objects.filter(color=name).update(color=value)
        Model.objects.exclude(color__startswith='#').update(color=NAMED['zinc'])


def to_names(apps, schema_editor):
    back = {value: name for name, value in NAMED.items()}
    for model in ('LeadStatus', 'LeadLabel'):
        Model = apps.get_model('leads', model)
        for row in Model.objects.all():
            Model.objects.filter(pk=row.pk).update(color=back.get(row.color.lower(), 'zinc'))


class Migration(migrations.Migration):
    dependencies = [('leads', '0005_send_from_and_email_triggers')]

    operations = [
        migrations.AlterField('leadstatus', 'color', models.CharField(max_length=10, default='#a1a1aa')),
        migrations.AlterField('leadlabel', 'color', models.CharField(max_length=10, default='#a1a1aa')),
        migrations.RunPython(to_hex, to_names),
        migrations.AlterField('leadstatus', 'color', models.CharField(max_length=7, default='#a1a1aa', validators=[HEX])),
        migrations.AlterField('leadlabel', 'color', models.CharField(max_length=7, default='#a1a1aa', validators=[HEX])),
    ]
