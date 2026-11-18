"""
Testes das telas de câmara fria, estoque de caixas, pedidos e expedição.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from .etiquetas import conteudo_qr_caixa
from .models import (
    Armazenamento,
    Caixa,
    Cliente,
    Desembarque,
    Embarcacao,
    Especie,
    ItemPedido,
    LeituraExpedicao,
    LoteProduto,
    Pedido,
    Produto,
    Remessa,
)
from .services import registrar_entrada_camara, registrar_leitura_expedicao

JSON = {'HTTP_ACCEPT': 'application/json'}


# ── FIXTURES ────────────────────────────────────────────────────────────────

@pytest.fixture
def especie(db):
    return Especie.objects.create(nome_comum='Pescada Amarela', nome_cientifico='Cynoscion acoupa')


@pytest.fixture
def lote(especie):
    emb = Embarcacao.objects.create(rgp='RGP001', nome='Barco', categoria='artesanal')
    d = Desembarque.objects.create(embarcacao=emb, especie=especie, quantidade=300,
                                   data_hora=timezone.now(), local='Cais 1')
    return LoteProduto.objects.create(codigo_lote='20261118-RGP001-0001', desembarque=d, especie=especie,
                                      peso_liquido=287, qualidade='FR', status_estoque='N')


@pytest.fixture
def produto(especie):
    return Produto.objects.create(codigo='PA-20', descricao='Pescada Inteira 20 kg', especie=especie,
                                  embalagem='Caixa 20 kg', peso_nominal_kg=Decimal('20'), validade_dias=365)


@pytest.fixture
def camara(db):
    return Armazenamento.objects.create(nome_local='Câmara 1', tipo='CF')


@pytest.fixture
def usuario(db):
    return User.objects.create_user('op', password='senha123')


@pytest.fixture
def admin_client(client, db):
    User.objects.create_superuser('admin', password='senha123')
    client.login(username='admin', password='senha123')
    return client


@pytest.fixture
def cliente(db):
    return Cliente.objects.create(nome='Peixaria Central', cpf_cnpj='12345678000190',
                                  endereco='Rua A, 10', cidade='Parnaíba', uf='PI')


def caixa(lote, produto, peso='20', fabricacao=None):
    return Caixa.objects.create(lote=lote, produto=produto, peso_liquido=Decimal(peso),
                                data_fabricacao=fabricacao or date.today())


def caixa_estocada(lote, produto, camara, usuario, **kw):
    return registrar_entrada_camara(caixa(lote, produto, **kw).numero, camara, usuario)


def novo_pedido(cliente, produto, qtd=2, preco='18.50'):
    p = Pedido.objects.create(cliente=cliente, data_pedido=date.today())
    ItemPedido.objects.create(pedido=p, produto=produto, quantidade_caixas=qtd, preco_kg=Decimal(preco))
    return p


def logar_grupo(client, grupo):
    user = User.objects.create_user(f'u_{grupo}', password='senha123')
    user.groups.add(Group.objects.get(name=grupo))
    client.login(username=user.username, password='senha123')
    return client


# ── CÂMARA ──────────────────────────────────────────────────────────────────

def test_camara_leitura_json_coloca_em_estoque(admin_client, lote, produto, camara):
    c = caixa(lote, produto)
    resp = admin_client.post(reverse('core:leitura_camara'),
                             {'local': camara.pk, 'posicao': 'R1', 'codigo': c.numero}, **JSON)
    dados = resp.json()
    assert dados['ok'] and dados['caixa']['numero'] == c.numero and dados['caixa']['peso'] == '20,000'
    c.refresh_from_db()
    assert (c.status, c.local, c.posicao) == (Caixa.STATUS_ESTOQUE, camara, 'R1')
    # câmara e posição ficam lembradas para a próxima leitura
    form = admin_client.get(reverse('core:leitura_camara')).context['form']
    assert form.initial == {'local': camara.pk, 'posicao': 'R1'}


def test_camara_bloqueia_duplicada_json(admin_client, lote, produto, camara, usuario):
    c = caixa_estocada(lote, produto, camara, usuario)
    dados = admin_client.post(reverse('core:leitura_camara'),
                              {'local': camara.pk, 'codigo': c.numero}, **JSON).json()
    assert not dados['ok'] and 'já em estoque' in dados['mensagem']


def test_camara_aceita_qr(admin_client, lote, produto, camara):
    c = caixa(lote, produto)
    dados = admin_client.post(reverse('core:leitura_camara'),
                              {'local': camara.pk, 'codigo': conteudo_qr_caixa(c)}, **JSON).json()
    assert dados['ok']


def test_camara_sem_javascript_redireciona_com_mensagem(admin_client, lote, produto, camara):
    c = caixa(lote, produto)
    resp = admin_client.post(reverse('core:leitura_camara'), {'local': camara.pk, 'codigo': c.numero}, follow=True)
    assert f'Caixa {c.numero} em estoque' in resp.content.decode()


def test_camara_leitura_invalida(admin_client, camara):
    dados = admin_client.post(reverse('core:leitura_camara'), {'local': camara.pk, 'codigo': ''}, **JSON).json()
    assert not dados['ok']


def test_fiscal_nao_le_na_camara(client, db):
    logar_grupo(client, 'Fiscal')
    assert client.get(reverse('core:leitura_camara')).status_code == 403


# ── ESTOQUE DE CAIXAS ───────────────────────────────────────────────────────

def test_estoque_lista_so_em_estoque_com_totais(admin_client, lote, produto, camara, usuario):
    caixa_estocada(lote, produto, camara, usuario, peso='20')
    caixa_estocada(lote, produto, camara, usuario, peso='15')
    caixa(lote, produto)  # embalada, fora da câmara
    ctx = admin_client.get(reverse('core:estoque_caixas')).context
    assert ctx['totais'] == {'volumes': 2, 'kg': Decimal('35')}
    assert list(ctx['por_produto'])[0]['volumes'] == 2


def test_estoque_filtra_faixa_de_validade(admin_client, lote, produto, camara, usuario):
    caixa_estocada(lote, produto, camara, usuario, fabricacao=date.today() - timedelta(days=300))  # vence em 65 dias
    caixa_estocada(lote, produto, camara, usuario)                                                 # vence em 365
    url = reverse('core:estoque_caixas')
    assert admin_client.get(url, {'faixa': 'ate90'}).context['totais']['volumes'] == 1
    assert admin_client.get(url, {'faixa': 'acima270'}).context['totais']['volumes'] == 1


# ── PEDIDOS ─────────────────────────────────────────────────────────────────

def dados_pedido(cliente, produto, **extra):
    dados = {
        'cliente': cliente.pk, 'data_pedido': '2026-11-18', 'condicao_pagamento': '28 dias',
        'itens-TOTAL_FORMS': '3', 'itens-INITIAL_FORMS': '0', 'itens-MIN_NUM_FORMS': '1', 'itens-MAX_NUM_FORMS': '1000',
        'itens-0-produto': produto.pk, 'itens-0-quantidade_caixas': '10', 'itens-0-preco_kg': '18.50',
    }
    dados.update(extra)
    return dados


def test_criar_pedido_com_itens(admin_client, cliente, produto):
    resp = admin_client.post(reverse('core:novo_pedido'), dados_pedido(cliente, produto))
    pedido = Pedido.objects.get()
    assert resp.url == reverse('core:detalhe_pedido', args=[pedido.pk])
    assert pedido.numero == 1 and pedido.status == Pedido.STATUS_ABERTO
    assert pedido.endereco_entrega == 'Rua A, 10 - Parnaíba - PI'  # veio do cadastro do cliente
    assert pedido.itens.get().quantidade_caixas == 10
    assert pedido.valor_estimado == Decimal('3700.00')  # 10 × 20 kg × 18,50


def test_pedido_rejeita_produto_repetido(admin_client, cliente, produto):
    resp = admin_client.post(reverse('core:novo_pedido'), dados_pedido(cliente, produto, **{
        'itens-1-produto': produto.pk, 'itens-1-quantidade_caixas': '5', 'itens-1-preco_kg': '18.50',
    }))
    assert resp.status_code == 200
    assert 'Produto repetido' in resp.content.decode()
    assert not Pedido.objects.exists()


def test_pedido_exige_ao_menos_um_item(admin_client, cliente, produto):
    dados = dados_pedido(cliente, produto)
    for campo in ('itens-0-produto', 'itens-0-quantidade_caixas', 'itens-0-preco_kg'):
        dados.pop(campo)
    resp = admin_client.post(reverse('core:novo_pedido'), dados)
    assert resp.status_code == 200 and not Pedido.objects.exists()


def test_pedido_em_separacao_nao_edita(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto)
    registrar_leitura_expedicao(pedido, caixa_estocada(lote, produto, camara, usuario).numero, usuario)
    resp = admin_client.get(reverse('core:editar_pedido', args=[pedido.pk]))
    assert resp.url == reverse('core:detalhe_pedido', args=[pedido.pk])


def test_lista_busca_por_numero_e_cliente(admin_client, cliente, produto):
    pedido = novo_pedido(cliente, produto)
    url = reverse('core:listar_pedidos')
    assert list(admin_client.get(url, {'q': str(pedido.numero)}).context['pedidos']) == [pedido]
    assert list(admin_client.get(url, {'q': 'central'}).context['pedidos']) == [pedido]
    assert list(admin_client.get(url, {'q': 'outro'}).context['pedidos']) == []
    assert admin_client.get(url).context['pedidos'][0].pedida == 2


def test_espelho_mostra_estoque_disponivel(admin_client, cliente, produto, lote, camara, usuario):
    caixa_estocada(lote, produto, camara, usuario)
    pedido = novo_pedido(cliente, produto, qtd=5)
    ctx = admin_client.get(reverse('core:detalhe_pedido', args=[pedido.pk])).context
    assert ctx['itens'][0].estoque_volumes == 1
    assert 'Estoque insuficiente' in admin_client.get(reverse('core:detalhe_pedido', args=[pedido.pk])).content.decode()


def test_cancelar_pedido(admin_client, cliente, produto):
    pedido = novo_pedido(cliente, produto)
    admin_client.post(reverse('core:cancelar_pedido', args=[pedido.pk]))
    pedido.refresh_from_db()
    assert pedido.status == Pedido.STATUS_CANCELADO


def test_cancelar_com_leituras_bloqueado(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto)
    registrar_leitura_expedicao(pedido, caixa_estocada(lote, produto, camara, usuario).numero, usuario)
    resp = admin_client.post(reverse('core:cancelar_pedido', args=[pedido.pk]), follow=True)
    assert 'Estorne as leituras' in resp.content.decode()
    pedido.refresh_from_db()
    assert pedido.status == Pedido.STATUS_SEPARACAO


# ── EXPEDIÇÃO ───────────────────────────────────────────────────────────────

def test_leitura_expedicao_json_atualiza_progresso(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto, qtd=2)
    c = caixa_estocada(lote, produto, camara, usuario)
    dados = admin_client.post(reverse('core:expedicao_pedido', args=[pedido.pk]), {'codigo': c.numero}, **JSON).json()
    assert dados['ok']
    assert (dados['progresso']['atendida'], dados['progresso']['percentual']) == (1, 50)
    assert dados['estornar_url'] == reverse('core:estornar_leitura', args=[LeituraExpedicao.objects.get().pk])


def test_leitura_expedicao_excesso_json(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto, qtd=1)
    url = reverse('core:expedicao_pedido', args=[pedido.pk])
    admin_client.post(url, {'codigo': caixa_estocada(lote, produto, camara, usuario).numero}, **JSON)
    dados = admin_client.post(url, {'codigo': caixa_estocada(lote, produto, camara, usuario).numero}, **JSON).json()
    assert not dados['ok'] and 'excede' in dados['mensagem']
    assert dados['progresso']['atendida'] == 1


def test_tela_expedicao_de_pedido_expedido_redireciona(admin_client, cliente, produto):
    pedido = novo_pedido(cliente, produto)
    pedido.status = Pedido.STATUS_EXPEDIDO
    pedido.save()
    resp = admin_client.get(reverse('core:expedicao_pedido', args=[pedido.pk]))
    assert resp.url == reverse('core:detalhe_pedido', args=[pedido.pk])


def test_operador_le_mas_nao_estorna(client, cliente, produto, lote, camara, usuario):
    logar_grupo(client, 'Operador')
    pedido = novo_pedido(cliente, produto)
    c = caixa_estocada(lote, produto, camara, usuario)
    assert client.post(reverse('core:expedicao_pedido', args=[pedido.pk]), {'codigo': c.numero}, **JSON).json()['ok']
    leitura = LeituraExpedicao.objects.get()
    assert client.post(reverse('core:estornar_leitura', args=[leitura.pk])).status_code == 403


def test_estornar_ultima_leitura_reabre_pedido(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto)
    leitura = registrar_leitura_expedicao(pedido, caixa_estocada(lote, produto, camara, usuario).numero, usuario)
    admin_client.post(reverse('core:estornar_leitura', args=[leitura.pk]))
    pedido.refresh_from_db()
    leitura.caixa.refresh_from_db()
    assert pedido.status == Pedido.STATUS_ABERTO
    assert leitura.caixa.status == Caixa.STATUS_ESTOQUE


DADOS_REMESSA = {'nota_fiscal_saida': 'NF-123', 'dados_transporte': 'Transp. X / José',
                 'tipo_veiculo': 'CAMINHAO', 'placa_veiculo': 'ABC1D23', 'numero_lacre': 'L-9'}


def test_concluir_expedicao_cria_remessa_e_baixa_lote(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto, qtd=2)
    for _ in range(2):
        registrar_leitura_expedicao(pedido, caixa_estocada(lote, produto, camara, usuario).numero, usuario)
    resp = admin_client.post(reverse('core:concluir_expedicao', args=[pedido.pk]), DADOS_REMESSA)
    assert resp.url == reverse('core:detalhe_pedido', args=[pedido.pk])
    pedido.refresh_from_db()
    lote.refresh_from_db()
    remessa = Remessa.objects.get()
    assert pedido.status == Pedido.STATUS_EXPEDIDO and pedido.remessa == remessa
    assert list(remessa.lotes.all()) == [lote]
    assert remessa.nome_comprador == 'Peixaria Central' and remessa.numero_lacre == 'L-9'
    assert lote.status_estoque == 'E'  # todas as caixas do lote saíram


def test_concluir_parcial_mantem_lote_com_saldo(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto, qtd=5)
    registrar_leitura_expedicao(pedido, caixa_estocada(lote, produto, camara, usuario).numero, usuario)
    caixa_estocada(lote, produto, camara, usuario)  # sobra no estoque
    get = admin_client.get(reverse('core:concluir_expedicao', args=[pedido.pk]))
    assert get.context['parcial'] and get.context['faltam'] == 4
    admin_client.post(reverse('core:concluir_expedicao', args=[pedido.pk]), DADOS_REMESSA)
    lote.refresh_from_db()
    assert lote.status_estoque == 'N'


def test_concluir_sem_leituras_bloqueado(admin_client, cliente, produto):
    pedido = novo_pedido(cliente, produto)
    resp = admin_client.post(reverse('core:concluir_expedicao', args=[pedido.pk]), DADOS_REMESSA)
    assert resp.status_code == 200
    assert 'só pedidos em separação' in resp.content.decode()
    assert not Remessa.objects.exists()


def test_concluir_exige_nf_e_transporte(admin_client, cliente, produto, lote, camara, usuario):
    pedido = novo_pedido(cliente, produto)
    registrar_leitura_expedicao(pedido, caixa_estocada(lote, produto, camara, usuario).numero, usuario)
    resp = admin_client.post(reverse('core:concluir_expedicao', args=[pedido.pk]), {})
    assert set(resp.context['form'].errors) == {'nota_fiscal_saida', 'dados_transporte'}


# ── MENU ────────────────────────────────────────────────────────────────────

def test_menu_agrupado_marca_grupo_ativo(admin_client):
    html = admin_client.get(reverse('core:listar_pedidos')).content.decode()
    for grupo in ('Porto', 'Produção', 'Estoque', 'Vendas', 'Relatórios'):
        assert f'>{grupo}</summary>' in html
    assert 'class="active">Vendas</summary>' in html
