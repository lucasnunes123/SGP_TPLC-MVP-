from django.db import migrations


MODELS_CORE = [
    'embarcacao', 'especie', 'desembarque', 'loteproduto',
    'processamento', 'estabelecimentosif', 'armazenamento',
    'movimentacaoestoque', 'remessa', 'documento',
]


def criar_grupos(apps, schema_editor):
    # apps.get_model() é a forma segura de acessar models dentro de migrations
    # (nunca importar direto, pois o model pode ter mudado desde esta migration)
    Group = apps.get_model('auth', 'Group')
    Permission = apps.get_model('auth', 'Permission')
    ContentType = apps.get_model('contenttypes', 'ContentType')

    admin_group, _  = Group.objects.get_or_create(name='Administrador')
    fiscal_group, _ = Group.objects.get_or_create(name='Fiscal')
    oper_group, _   = Group.objects.get_or_create(name='Operador')

    # Busca todos os ContentTypes do app 'core'
    # ContentType = registro interno do Django que representa cada model
    cts = ContentType.objects.filter(app_label='core', model__in=MODELS_CORE)
    todas = Permission.objects.filter(content_type__in=cts)

    # Administrador: todas as permissões
    admin_group.permissions.set(todas)

    # Fiscal: só leitura (codename começa com 'view_')
    fiscal_group.permissions.set(todas.filter(codename__startswith='view_'))

    # Operador: adicionar, editar e visualizar — sem deletar
    oper_group.permissions.set(
        todas.exclude(codename__startswith='delete_')
    )


def remover_grupos(apps, schema_editor):
    # Função inversa: chamada se alguém fizer migrate --reverse
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name__in=['Administrador', 'Fiscal', 'Operador']).delete()


class Migration(migrations.Migration):

    dependencies = [
        # Precisa que os models do core já existam (0002)
        ('core', '0002_armazenamento_estabelecimentosif_and_more'),
        # E que o sistema de auth do Django já esteja pronto
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(criar_grupos, remover_grupos),
    ]
