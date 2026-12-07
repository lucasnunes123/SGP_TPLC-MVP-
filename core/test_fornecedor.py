"""
Testes do cadastro de Fornecedor e da chegada de pescado por caminhão.
"""
import pytest
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.urls import reverse
from django.utils import timezone

from .forms import DesembarqueForm
from .models import Desembarque, Embarcacao, Especie, Fornecedor, LoteProduto
from .services import gerar_codigo_lote


@pytest.fixture
def especie(db):
    return Especie.objects.create(nome_comum='Tilapia', nome_cientifico='Oreochromis niloticus')


@pytest.fixture
def fornecedor(db):
    return Fornecedor.objects.create(nome='Pescados do Delta LTDA', cpf_cnpj='12345678000190')


@pytest.fixture
def embarcacao(db):
    return Embarcacao.objects.create(rgp='RGP001', nome='Barco', categoria='artesanal')


def novo_desembarque(especie, **kwargs):
    dados = dict(especie=especie, quantidade=500, data_hora=timezone.now(), local='Portaria')
    dados.update(kwargs)
    return Desembarque(**dados)


# ── CADASTRO ────────────────────────────────────────────────────────────────

def test_cnpj_normalizado_para_digitos(db):
    f = Fornecedor(nome='X', tipo_pessoa='PJ', cpf_cnpj='12.345.678/0001-90')
    f.full_clean()
    assert f.cpf_cnpj == '12345678000190'


def test_cpf_com_tamanho_errado_invalido(db):
    f = Fornecedor(nome='Pescador', tipo_pessoa='PF', cpf_cnpj='123.456.789')
    with pytest.raises(ValidationError, match='CPF deve ter 11'):
        f.full_clean()


def test_cnpj_duplicado_mesmo_com_pontuacao_diferente(fornecedor):
    f = Fornecedor(nome='Outro', tipo_pessoa='PJ', cpf_cnpj='12.345.678/0001-90')
    with pytest.raises(ValidationError):
        f.full_clean()


def test_str_prefere_nome_fantasia(fornecedor):
    fornecedor.nome_fantasia = 'Delta Peixes'
    assert str(fornecedor) == 'Delta Peixes'


# ── DESEMBARQUE POR CAMINHÃO ────────────────────────────────────────────────

def test_caminhao_exige_fornecedor_e_placa(especie):
    d = novo_desembarque(especie, tipo_origem=Desembarque.ORIGEM_CAMINHAO)
    with pytest.raises(ValidationError) as erro:
        d.full_clean()
    assert {'fornecedor', 'veiculo_placa'} <= set(erro.value.message_dict)


def test_caminhao_nao_aceita_embarcacao(especie, fornecedor, embarcacao):
    d = novo_desembarque(especie, tipo_origem=Desembarque.ORIGEM_CAMINHAO, fornecedor=fornecedor,
                         veiculo_placa='ABC1D23', embarcacao=embarcacao)
    with pytest.raises(ValidationError, match='não tem embarcação'):
        d.full_clean()


def test_embarcacao_exige_barco(especie):
    d = novo_desembarque(especie, tipo_origem=Desembarque.ORIGEM_EMBARCACAO)
    with pytest.raises(ValidationError, match='Informe a embarcação'):
        d.full_clean()


def test_caminhao_valido_e_origem_display(especie, fornecedor):
    d = novo_desembarque(especie, tipo_origem=Desembarque.ORIGEM_CAMINHAO, fornecedor=fornecedor,
                         veiculo_placa='ABC1D23')
    d.full_clean()
    d.save()
    assert d.origem_display == 'Pescados do Delta LTDA (caminhão ABC1D23)'
    assert d.identificador_origem == f'F{fornecedor.pk:04d}'


def test_desembarque_por_barco_herda_fornecedor_do_barco(especie, fornecedor, embarcacao):
    embarcacao.fornecedor = fornecedor
    embarcacao.save()
    d = novo_desembarque(especie, embarcacao=embarcacao)
    d.save()
    assert d.fornecedor == fornecedor
    assert d.identificador_origem == 'RGP001'  # lote continua com o RGP do barco


def test_codigo_lote_de_caminhao(especie, fornecedor):
    from datetime import date
    d = novo_desembarque(especie, tipo_origem=Desembarque.ORIGEM_CAMINHAO, fornecedor=fornecedor,
                         veiculo_placa='ABC1D23')
    d.save()
    codigo = gerar_codigo_lote(d.identificador_origem, date(2026, 11, 16))
    assert codigo == f'20261116-F{fornecedor.pk:04d}-0001'


def test_apagar_fornecedor_com_desembarque_e_bloqueado(especie, fornecedor):
    novo_desembarque(especie, tipo_origem=Desembarque.ORIGEM_CAMINHAO, fornecedor=fornecedor,
                     veiculo_placa='ABC1D23').save()
    with pytest.raises(ProtectedError):
        fornecedor.delete()


def test_apagar_embarcacao_com_desembarque_e_bloqueado(especie, embarcacao):
    """Antes era CASCADE: apagar o barco apagava descargas e lotes."""
    novo_desembarque(especie, embarcacao=embarcacao).save()
    with pytest.raises(ProtectedError):
        embarcacao.delete()


# ── TELA DE DESEMBARQUE ─────────────────────────────────────────────────────

def test_form_desembarque_lista_so_fornecedores_ativos(fornecedor):
    Fornecedor.objects.create(nome='Inativo', cpf_cnpj='99999999000199', ativo=False)
    assert list(DesembarqueForm().fields['fornecedor'].queryset) == [fornecedor]


def test_registrar_desembarque_por_caminhao_gera_lote(client, especie, fornecedor):
    User.objects.create_superuser('admin', password='senha123')
    client.login(username='admin', password='senha123')
    resposta = client.post(reverse('core:registrar_desembarque'), {
        'tipo_origem': 'CAM',
        'fornecedor': fornecedor.pk,
        'veiculo_placa': 'ABC1D23',
        'motorista_nome': 'José',
        'especie': especie.pk,
        'quantidade': 800,
        'data_hora': '2026-11-16T08:00',
        'local': 'Portaria',
        'peso_liquido': 780,
        'qualidade': 'FR',
    })
    assert resposta.status_code == 200, resposta.context['form_desembarque'].errors
    lote = LoteProduto.objects.get()
    assert lote.codigo_lote == f'20261116-F{fornecedor.pk:04d}-0001'
    assert lote.desembarque.fornecedor == fornecedor


def test_grupos_recebem_permissoes_de_fornecedor(db):
    assert Group.objects.get(name='Fiscal').permissions.filter(codename='view_fornecedor').exists()
    assert Group.objects.get(name='Operador').permissions.filter(codename='add_fornecedor').exists()
    assert not Group.objects.get(name='Operador').permissions.filter(codename='delete_fornecedor').exists()
