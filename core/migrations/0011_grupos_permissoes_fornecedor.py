from django.contrib.auth.management import create_permissions
from django.db import migrations


MODELS_NOVOS = ['fornecedor']


def atualizar_grupos(apps, schema_editor):
    # Mesmo padrão da 0009: cria as permissões antes de atribuir (ver comentário lá)
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    admin_group, _ = Group.objects.get_or_create(name='Administrador')
    fiscal_group, _ = Group.objects.get_or_create(name='Fiscal')
    oper_group, _ = Group.objects.get_or_create(name='Operador')

    cts = ContentType.objects.filter(app_label='core', model__in=MODELS_NOVOS)
    novas = Permission.objects.filter(content_type__in=cts)

    admin_group.permissions.add(*novas)
    fiscal_group.permissions.add(*novas.filter(codename__startswith='view_'))
    oper_group.permissions.add(*novas.exclude(codename__startswith='delete_'))


def reverter_grupos(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    cts = ContentType.objects.filter(app_label='core', model__in=MODELS_NOVOS)
    permissoes = Permission.objects.filter(content_type__in=cts)
    for grupo in Group.objects.filter(name__in=['Administrador', 'Fiscal', 'Operador']):
        grupo.permissions.remove(*permissoes)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0010_fornecedor'),
    ]

    operations = [
        migrations.RunPython(atualizar_grupos, reverter_grupos),
    ]
