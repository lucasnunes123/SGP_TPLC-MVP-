from django.db import migrations


MODELS_NOVOS = ['atracacao', 'tripulante', 'tarifa']


def atualizar_grupos(apps, schema_editor):
    # Re-executa a mesma lógica de 0003_grupos_permissoes.py, mas só para os
    # models novos (atracacao, tripulante, tarifa), somando às permissões
    # já atribuídas antes — sem mexer no que já estava configurado.
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    admin_group = Group.objects.get(name='Administrador')
    fiscal_group = Group.objects.get(name='Fiscal')
    oper_group = Group.objects.get(name='Operador')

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

    for nome in ('Administrador', 'Fiscal', 'Operador'):
        Group.objects.get(name=nome).permissions.remove(*permissoes)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0006_desembarque_hidrometro_final_and_more'),
    ]

    operations = [
        migrations.RunPython(atualizar_grupos, reverter_grupos),
    ]
