"""
Testes do fluxo industrial: pesagem → rendimento → túnel → caixa → câmara → pedido → expedição.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, User
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.utils import timezone

from .models import (
    Armazenamento,
    Caixa,
    Classificacao,
    Cliente,
    Desembarque,
    Embarcacao,
    Especie,
    ItemPedido,
    LeituraExpedicao,
    LoteProduto,
    Pedido,
    Pesagem,
    Produto,
    Recipiente,
)
from .services import (
    OperacaoBloqueada,
    estornar_leitura_expedicao,
    fechar_lote_tunel,
    gerar_codigo_lote,
    proximo_numero,
    registrar_entrada_camara,
    registrar_leitura_expedicao,
    resumo_validade,
)


# ── FIXTURES ────────────────────────────────────────────────────────────────

@pytest.fixture
def usuario(db):
    return User.objects.create_user('operador', password='senha123')


@pytest.fixture
def especie(db):
    return Especie.objects.create(nome_comum='Pescada Amarela', nome_cientifico='Cynoscion acoupa')


@pytest.fixture
def lote(db, especie):
    emb = Embarcacao.objects.create(rgp='RGP001', nome='Barco', categoria='artesanal')
    desembarque = Desembarque.objects.create(
        embarcacao=emb, especie=especie, quantidade=300, data_hora=timezone.now(), local='Cais 1',
    )
    return LoteProduto.objects.create(
        codigo_lote='20261116-RGP001-0001', desembarque=desembarque, especie=especie,
        peso_liquido=287, qualidade='FR', status_estoque='N',
    )


@pytest.fixture
def recipiente(db):
    return Recipiente.objects.create(nome='Basqueta 60L', tara_kg=Decimal('2.500'))


@pytest.fixture
def classificacao(db):
    return Classificacao.objects.create(grupo='INTEIRO', descricao='1 a 2 kg')


@pytest.fixture
def tunel(db):
    return Armazenamento.objects.create(nome_local='Túnel 1', tipo='TU')


@pytest.fixture
def camara(db):
    return Armazenamento.objects.create(nome_local='Câmara 1', tipo='CF')


@pytest.fixture
def produto(db, especie, classificacao):
    return Produto.objects.create(
        codigo='PA-INT-20', descricao='Pescada Amarela Inteira Cx 20 kg', especie=especie,
        classificacao=classificacao, embalagem='Caixa papelão 20 kg',
        peso_nominal_kg=Decimal('20'), validade_dias=365,
    )


def nova_caixa(lote, produto, peso='20', fabricacao=None):
    return Caixa.objects.create(
        lote=lote, produto=produto, peso_liquido=Decimal(peso),
        data_fabricacao=fabricacao or date.today(),
    )


@pytest.fixture
def caixa_em_estoque(lote, produto, camara, usuario):
    caixa = nova_caixa(lote, produto)
    return registrar_entrada_camara(caixa.numero, camara, usuario)


@pytest.fixture
def pedido(db, produto):
    cliente = Cliente.objects.create(nome='Peixaria Central', cpf_cnpj='12.345.678/0001-90')
    p = Pedido.objects.create(cliente=cliente, data_pedido=date.today())
    ItemPedido.objects.create(pedido=p, produto=produto, quantidade_caixas=2, preco_kg=Decimal('18.50'))
    return p


# ── NUMERAÇÃO ───────────────────────────────────────────────────────────────

def test_proximo_numero_incrementa(db):
    assert [proximo_numero('x') for _ in range(3)] == [1, 2, 3]


def test_codigo_lote_usa_data_informada_e_respeita_lotes_antigos(lote):
    # já existe ...-0001 criado sem contador: o próximo precisa ser 0002
    codigo = gerar_codigo_lote(lote.desembarque.embarcacao, date(2026, 11, 16))
    assert codigo == '20261116-RGP001-0002'


def test_numero_caixa_e_unico_e_numerico(lote, produto):
    c1, c2 = nova_caixa(lote, produto), nova_caixa(lote, produto)
    assert c1.numero != c2.numero
    assert c1.numero.isdigit() and len(c1.numero) == 10


# ── PESAGEM E RENDIMENTO ────────────────────────────────────────────────────

def test_pesagem_calcula_liquido_descontando_tara(lote, especie, recipiente):
    p = Pesagem.objects.create(
        lote=lote, tipo=Pesagem.TIPO_ENTRADA, data_hora=timezone.now(), especie=especie,
        recipiente=recipiente, quantidade_recipientes=4, peso_bruto=Decimal('110'),
    )
    assert p.tara_total == Decimal('10.000')
    assert p.peso_liquido == Decimal('100.000')


def test_pesagem_bruto_menor_que_tara_invalido(lote, especie, recipiente):
    p = Pesagem(lote=lote, tipo=Pesagem.TIPO_ENTRADA, data_hora=timezone.now(), especie=especie,
                recipiente=recipiente, quantidade_recipientes=4, peso_bruto=Decimal('9'))
    with pytest.raises(ValidationError):
        p.full_clean()


def test_tunel_so_em_pesagem_pos(lote, especie, tunel):
    p = Pesagem(lote=lote, tipo=Pesagem.TIPO_ENTRADA, data_hora=timezone.now(), especie=especie,
                peso_bruto=Decimal('50'), tunel=tunel)
    with pytest.raises(ValidationError):
        p.full_clean()


def test_rendimento_exemplo_287_para_261(lote, especie, tunel):
    agora = timezone.now()
    Pesagem.objects.create(lote=lote, tipo=Pesagem.TIPO_ENTRADA, data_hora=agora, especie=especie, peso_bruto=287)
    Pesagem.objects.create(lote=lote, tipo=Pesagem.TIPO_POS, data_hora=agora, especie=especie,
                           peso_bruto=261, tunel=tunel)
    assert lote.peso_entrada_kg == 287
    assert lote.peso_processado_kg == 261
    assert lote.rendimento_percentual == Decimal('90.94')


def test_rendimento_sem_entrada_e_none(lote):
    assert lote.rendimento_percentual is None


# ── TÚNEL ───────────────────────────────────────────────────────────────────

def test_fechar_tunel_exige_pesagem_no_tunel(lote, tunel, usuario):
    with pytest.raises(OperacaoBloqueada, match='não tem pesagens'):
        fechar_lote_tunel(lote, tunel, usuario)


def test_fechar_tunel_nao_duplica(lote, especie, tunel, usuario):
    Pesagem.objects.create(lote=lote, tipo=Pesagem.TIPO_POS, data_hora=timezone.now(), especie=especie,
                           peso_bruto=100, tunel=tunel)
    fechar_lote_tunel(lote, tunel, usuario)
    with pytest.raises(OperacaoBloqueada, match='já foi fechado'):
        fechar_lote_tunel(lote, tunel, usuario)


# ── CAIXA E CÂMARA ──────────────────────────────────────────────────────────

def test_caixa_calcula_validade_pelo_produto(lote, produto):
    caixa = nova_caixa(lote, produto, fabricacao=date(2026, 1, 1))
    assert caixa.data_validade == date(2027, 1, 1)


def test_entrada_camara_muda_status(caixa_em_estoque, camara):
    assert caixa_em_estoque.status == Caixa.STATUS_ESTOQUE
    assert caixa_em_estoque.local == camara


def test_entrada_camara_bloqueia_caixa_duplicada(caixa_em_estoque, camara, usuario):
    with pytest.raises(OperacaoBloqueada, match='já em estoque'):
        registrar_entrada_camara(caixa_em_estoque.numero, camara, usuario)


def test_entrada_camara_caixa_inexistente(camara, usuario):
    with pytest.raises(OperacaoBloqueada, match='não encontrada'):
        registrar_entrada_camara('9999999999', camara, usuario)


def test_tunel_nao_e_local_de_estoque(lote, produto, tunel, usuario):
    caixa = nova_caixa(lote, produto)
    with pytest.raises(OperacaoBloqueada, match='Túnel'):
        registrar_entrada_camara(caixa.numero, tunel, usuario)


# ── EXPEDIÇÃO ───────────────────────────────────────────────────────────────

def test_pedido_recebe_numero_sequencial(pedido):
    outro = Pedido.objects.create(cliente=pedido.cliente, data_pedido=date.today())
    assert outro.numero == pedido.numero + 1


def test_leitura_expede_caixa_e_atualiza_progresso(pedido, caixa_em_estoque, usuario):
    registrar_leitura_expedicao(pedido, caixa_em_estoque.numero, usuario)
    caixa_em_estoque.refresh_from_db()
    pedido.refresh_from_db()
    assert caixa_em_estoque.status == Caixa.STATUS_EXPEDIDA
    assert pedido.status == Pedido.STATUS_SEPARACAO
    assert (pedido.quantidade_embarcada, pedido.quantidade_pedida, pedido.progresso_percentual) == (1, 2, 50)
    assert pedido.itens.get().valor_real == Decimal('370.00')  # 20 kg × R$ 18,50


def test_leitura_bloqueia_mesma_caixa_duas_vezes(pedido, caixa_em_estoque, usuario):
    registrar_leitura_expedicao(pedido, caixa_em_estoque.numero, usuario)
    with pytest.raises(OperacaoBloqueada, match='já lida'):
        registrar_leitura_expedicao(pedido, caixa_em_estoque.numero, usuario)


def test_leitura_bloqueia_excesso_de_quantidade(pedido, lote, produto, camara, usuario):
    numeros = []
    for _ in range(3):
        numeros.append(registrar_entrada_camara(nova_caixa(lote, produto).numero, camara, usuario).numero)
    registrar_leitura_expedicao(pedido, numeros[0], usuario)
    registrar_leitura_expedicao(pedido, numeros[1], usuario)
    with pytest.raises(OperacaoBloqueada, match='excede'):
        registrar_leitura_expedicao(pedido, numeros[2], usuario)


def test_leitura_bloqueia_produto_fora_do_pedido(pedido, lote, especie, camara, usuario):
    outro = Produto.objects.create(codigo='PA-FILE', descricao='Filé', especie=especie,
                                   embalagem='Saco 1 kg', peso_nominal_kg=10)
    caixa = registrar_entrada_camara(nova_caixa(lote, outro).numero, camara, usuario)
    with pytest.raises(OperacaoBloqueada, match='não faz parte'):
        registrar_leitura_expedicao(pedido, caixa.numero, usuario)


def test_leitura_bloqueia_caixa_fora_do_estoque(pedido, lote, produto, usuario):
    caixa = nova_caixa(lote, produto)  # embalada, mas não passou na câmara
    with pytest.raises(OperacaoBloqueada, match='não está em estoque'):
        registrar_leitura_expedicao(pedido, caixa.numero, usuario)


def test_leitura_bloqueia_caixa_vencida(pedido, caixa_em_estoque, usuario):
    depois_do_vencimento = caixa_em_estoque.data_validade + timedelta(days=1)
    with pytest.raises(OperacaoBloqueada, match='vencida'):
        registrar_leitura_expedicao(pedido, caixa_em_estoque.numero, usuario, hoje=depois_do_vencimento)


def test_leitura_bloqueia_pedido_concluido(pedido, caixa_em_estoque, usuario):
    pedido.status = Pedido.STATUS_EXPEDIDO
    pedido.save()
    with pytest.raises(OperacaoBloqueada, match='não aceita'):
        registrar_leitura_expedicao(pedido, caixa_em_estoque.numero, usuario)


def test_estorno_devolve_caixa_ao_estoque(pedido, caixa_em_estoque, usuario):
    leitura = registrar_leitura_expedicao(pedido, caixa_em_estoque.numero, usuario)
    estornar_leitura_expedicao(leitura)
    caixa_em_estoque.refresh_from_db()
    assert caixa_em_estoque.status == Caixa.STATUS_ESTOQUE
    assert not LeituraExpedicao.objects.exists()


def test_banco_impede_caixa_em_duas_leituras(pedido, caixa_em_estoque, usuario):
    """Segunda linha de defesa: mesmo sem passar pelo service, o banco recusa."""
    item = pedido.itens.get()
    LeituraExpedicao.objects.create(item=item, caixa=caixa_em_estoque)
    with pytest.raises(IntegrityError):
        LeituraExpedicao.objects.create(item=item, caixa=caixa_em_estoque)


# ── VALIDADE E PERMISSÕES ───────────────────────────────────────────────────

def test_resumo_validade_por_faixa(lote, produto, camara, usuario):
    hoje = date.today()
    # produto com 365 dias: fabricada há 300 dias → vence em 65 → faixa "até 90"
    registrar_entrada_camara(nova_caixa(lote, produto, '20', hoje - timedelta(days=300)).numero, camara, usuario)
    registrar_entrada_camara(nova_caixa(lote, produto, '15', hoje).numero, camara, usuario)
    faixas = {f['chave']: f for f in resumo_validade(hoje)}
    assert (faixas['ate90']['volumes'], faixas['ate90']['kg']) == (1, Decimal('20'))
    assert (faixas['acima270']['volumes'], faixas['acima270']['kg']) == (1, Decimal('15'))
    assert faixas['91a180']['volumes'] == 0


def test_grupos_recebem_permissoes_dos_modelos_novos(db):
    assert Group.objects.get(name='Fiscal').permissions.filter(codename='view_caixa').exists()
    assert not Group.objects.get(name='Fiscal').permissions.filter(codename='add_caixa').exists()
    assert Group.objects.get(name='Operador').permissions.filter(codename='add_leituraexpedicao').exists()
    assert not Group.objects.get(name='Operador').permissions.filter(codename='delete_pedido').exists()
