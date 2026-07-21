"""
Testes automáticos do SGEP.

Conceitos-chave:
- @pytest.mark.django_db  -> permite que o teste leia/escreva no banco de teste
- fixture                 -> funcao que prepara dados reutilizaveis entre testes
- client                  -> simula um browser (faz GET/POST sem abrir o browser)
- assert                  -> verifica se uma condicao e verdadeira; falha = teste falhou
"""
import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from .forms import RemessaForm
from .models import Armazenamento, Atracacao, Desembarque, Embarcacao, Especie, LoteProduto, Tarifa


# ── FIXTURES ────────────────────────────────────────────────────────────────

@pytest.fixture
def usuario(db):
    return User.objects.create_superuser('testuser', password='senha123')


@pytest.fixture
def embarcacao(db):
    return Embarcacao.objects.create(rgp='RGP-TEST', nome='Barco Teste', categoria='artesanal')


@pytest.fixture
def especie(db):
    return Especie.objects.create(nome_comum='Tilapia', nome_cientifico='Oreochromis niloticus')


@pytest.fixture
def desembarque(db, embarcacao, especie):
    from django.utils import timezone
    return Desembarque.objects.create(
        embarcacao=embarcacao,
        especie=especie,
        quantidade=100,
        data_hora=timezone.now(),
        local='Cais 1',
        numero_nota_fiscal='NF-001',
    )


@pytest.fixture
def lote(db, desembarque, especie, usuario):
    return LoteProduto.objects.create(
        codigo_lote='20260101-RGP-TEST-0001',
        desembarque=desembarque,
        especie=especie,
        peso_liquido=95,
        qualidade='FR',
        status_estoque='N',
        created_by=usuario,
    )


@pytest.fixture
def atracacao(db, embarcacao):
    from django.utils import timezone
    return Atracacao.objects.create(
        embarcacao=embarcacao,
        local_cais='Cais 1',
        data_hora_atracacao=timezone.now(),
        responsavel_atracacao='Fiscal Teste',
    )


@pytest.fixture
def cliente_logado(client, usuario):
    """Client ja autenticado — evita repetir login em cada teste."""
    client.login(username='testuser', password='senha123')
    return client


# ── TESTES DE MODEL ─────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_embarcacao_str(embarcacao):
    assert str(embarcacao) == 'Barco Teste'


@pytest.mark.django_db
def test_especie_str(especie):
    assert str(especie) == 'Tilapia'


@pytest.mark.django_db
def test_lote_str(lote):
    assert str(lote) == '20260101-RGP-TEST-0001'


@pytest.mark.django_db
def test_timestamped_fields_preenchidos(lote):
    """created_at e updated_at devem ser preenchidos automaticamente."""
    assert lote.created_at is not None
    assert lote.updated_at is not None


@pytest.mark.django_db
def test_gerar_codigo_lote_formato(embarcacao, desembarque):
    from .views import _gerar_codigo_lote
    codigo = _gerar_codigo_lote(embarcacao)
    assert 'RGP-TEST' in codigo
    partes = codigo.split('-')
    assert partes[0].isdigit() and len(partes[0]) == 8


@pytest.mark.django_db
def test_codigos_lote_sequenciais(embarcacao, desembarque, especie, usuario):
    """Dois lotes criados devem ter sequencias diferentes."""
    from .views import _gerar_codigo_lote
    codigo1 = _gerar_codigo_lote(embarcacao)
    LoteProduto.objects.create(
        codigo_lote=codigo1, desembarque=desembarque,
        especie=especie, peso_liquido=50,
        qualidade='FR', status_estoque='N',
    )
    codigo2 = _gerar_codigo_lote(embarcacao)
    assert codigo1 != codigo2


# ── TESTES DE VIEW ──────────────────────────────────────────────────────────

def test_dashboard_redireciona_anonimo(client):
    """Usuario nao logado deve ser redirecionado para login."""
    response = client.get(reverse('core:dashboard'))
    assert response.status_code == 302
    assert '/accounts/login/' in response['Location']


@pytest.mark.django_db
def test_dashboard_acessivel_logado(cliente_logado):
    response = cliente_logado.get(reverse('core:dashboard'))
    assert response.status_code == 200


@pytest.mark.django_db
def test_listar_desembarques(cliente_logado, desembarque):
    response = cliente_logado.get(reverse('core:listar_desembarques'))
    assert response.status_code == 200
    assert 'Barco Teste' in response.content.decode()


@pytest.mark.django_db
def test_registrar_desembarque_get(cliente_logado):
    response = cliente_logado.get(reverse('core:registrar_desembarque'))
    assert response.status_code == 200
    assert 'form_desembarque' in response.context
    assert 'form_lote' in response.context


@pytest.mark.django_db
def test_registrar_desembarque_post_cria_registros(cliente_logado, embarcacao, especie):
    """POST valido deve criar 1 Desembarque e 1 LoteProduto."""
    from django.utils.timezone import now
    response = cliente_logado.post(reverse('core:registrar_desembarque'), {
        'embarcacao':         embarcacao.pk,
        'especie':            especie.pk,
        'quantidade':         200,
        'data_hora':          now().strftime('%Y-%m-%dT%H:%M'),
        'local':              'Cais 2',
        'numero_nota_fiscal': 'NF-999',
        'peso_liquido':       180,
        'qualidade':          'FR',
    })
    assert response.status_code in (200, 302)
    assert Desembarque.objects.filter(numero_nota_fiscal='NF-999').exists()
    assert LoteProduto.objects.filter(desembarque__numero_nota_fiscal='NF-999').exists()


@pytest.mark.django_db
def test_movimentacao_saida_expede_lote(cliente_logado, lote):
    """Movimentacao tipo Saida deve mudar status do lote para Expedido."""
    from django.utils.timezone import now
    local = Armazenamento.objects.create(nome_local='Camara 1', tipo='CF')
    cliente_logado.post(
        reverse('core:registrar_movimentacao', kwargs={'pk': lote.pk}),
        {
            'tipo_movimentacao': 'S',
            'local':             local.pk,
            'data_hora':         now().strftime('%Y-%m-%dT%H:%M'),
        },
    )
    lote.refresh_from_db()
    assert lote.status_estoque == 'E'


@pytest.mark.django_db
def test_detalhe_lote_404_inexistente(cliente_logado):
    response = cliente_logado.get(reverse('core:detalhe_lote', kwargs={'pk': 99999}))
    assert response.status_code == 404


@pytest.mark.django_db
def test_grupos_foram_criados(db):
    from django.contrib.auth.models import Group
    nomes = set(Group.objects.values_list('name', flat=True))
    assert {'Administrador', 'Fiscal', 'Operador'}.issubset(nomes)


@pytest.mark.django_db
def test_fiscal_tem_apenas_permissoes_view(db):
    from django.contrib.auth.models import Group
    fiscal = Group.objects.get(name='Fiscal')
    nao_view = fiscal.permissions.exclude(codename__startswith='view_')
    assert nao_view.count() == 0


# ── TESTES DE ATRACAÇÃO ──────────────────────────────────────────────────────

@pytest.mark.django_db
def test_atracacao_esta_atracada_true_quando_sem_desatracacao(atracacao):
    assert atracacao.esta_atracada is True


@pytest.mark.django_db
def test_atracacao_esta_atracada_false_apos_desatracar(atracacao):
    from django.utils.timezone import now
    atracacao.data_hora_desatracacao = now()
    atracacao.save()
    assert atracacao.esta_atracada is False


@pytest.mark.django_db
def test_desatracar_preenche_data_hora(cliente_logado, atracacao):
    from django.utils.timezone import now
    response = cliente_logado.post(
        reverse('core:desatracar', kwargs={'pk': atracacao.pk}),
        {'data_hora_desatracacao': now().strftime('%Y-%m-%dT%H:%M')},
    )
    assert response.status_code == 302
    atracacao.refresh_from_db()
    assert atracacao.data_hora_desatracacao is not None


@pytest.mark.django_db
def test_desembarque_aceita_atracacao_opcional(desembarque):
    """Desembarque sem atracacao vinculada deve continuar valido (vinculo opcional)."""
    assert desembarque.atracacao is None


@pytest.mark.django_db
def test_registrar_atracacao_com_tripulacao(cliente_logado, embarcacao):
    from django.utils.timezone import now
    response = cliente_logado.post(reverse('core:registrar_atracacao'), {
        'embarcacao':               embarcacao.pk,
        'local_cais':                'Cais 2',
        'data_hora_atracacao':       now().strftime('%Y-%m-%dT%H:%M'),
        'responsavel_atracacao':     'Fiscal Teste',
        'telefone_responsavel':      '',
        'observacoes':               '',
        'tripulantes-TOTAL_FORMS':   '1',
        'tripulantes-INITIAL_FORMS': '0',
        'tripulantes-MIN_NUM_FORMS': '1',
        'tripulantes-MAX_NUM_FORMS': '1000',
        'tripulantes-0-nome_completo': 'João da Silva',
        'tripulantes-0-cpf_cnpj':      '000.000.000-00',
    })
    assert response.status_code == 302
    nova = Atracacao.objects.get(local_cais='Cais 2')
    assert nova.tripulantes.count() == 1


# ── TESTES DE ORDEM DE SAÍDA (Remessa) ───────────────────────────────────────

@pytest.mark.django_db
def test_remessa_exige_comprador_ou_sif(lote):
    from django.utils.timezone import now
    form = RemessaForm(data={
        'remessa-lotes':             [lote.pk],
        'remessa-data_hora_saida':   now().strftime('%Y-%m-%dT%H:%M'),
        'remessa-nota_fiscal_saida': 'NF-SAIDA-001',
        'remessa-dados_transporte':  'Transportadora X, placa ABC-1234',
    }, prefix='remessa')
    assert not form.is_valid()
    assert 'destinatário' in str(form.errors).lower() or 'comprador' in str(form.errors).lower()


@pytest.mark.django_db
def test_remessa_valida_com_comprador_avulso(lote):
    from django.utils.timezone import now
    form = RemessaForm(data={
        'remessa-lotes':             [lote.pk],
        'remessa-data_hora_saida':   now().strftime('%Y-%m-%dT%H:%M'),
        'remessa-nome_comprador':    'Comprador Avulso',
        'remessa-nota_fiscal_saida': 'NF-SAIDA-002',
        'remessa-dados_transporte':  'Transportadora X, placa ABC-1234',
    }, prefix='remessa')
    assert form.is_valid(), form.errors


# ── TESTES DE TARIFA ─────────────────────────────────────────────────────────

@pytest.mark.django_db
def test_tarifa_str():
    from datetime import date
    from decimal import Decimal
    tarifa = Tarifa.objects.create(
        servico='Fornecimento de água',
        categoria='PRINCIPAL',
        unidade_cobranca='M3',
        valor=Decimal('5.50'),
        vigente_desde=date.today(),
    )
    assert 'Fornecimento de água' in str(tarifa)
    assert 'R$ 5.50' in str(tarifa)
