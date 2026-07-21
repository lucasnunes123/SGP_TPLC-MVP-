import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


# Lista de todos os models que recebem os campos de auditoria
MODELS = [
    'armazenamento',
    'desembarque',
    'documento',
    'embarcacao',
    'especie',
    'estabelecimentosif',
    'loteproduto',
    'movimentacaoestoque',
    'processamento',
    'remessa',
]


def _add_fields(model_name):
    """Gera as 3 operações AddField para um model."""
    return [
        migrations.AddField(
            model_name=model_name,
            name='created_at',
            # preserve_default=False: o default existe só para preencher
            # linhas antigas — o model em si usa auto_now_add sem default.
            field=models.DateTimeField(auto_now_add=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name=model_name,
            name='updated_at',
            field=models.DateTimeField(auto_now=True, default=django.utils.timezone.now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name=model_name,
            name='created_by',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='+',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0003_grupos_permissoes'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    # Achata a lista de listas em uma lista única de operações
    operations = [op for model in MODELS for op in _add_fields(model)]