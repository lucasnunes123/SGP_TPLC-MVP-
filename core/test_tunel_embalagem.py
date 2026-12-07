"""
Testes do painel de túnel, da embalagem (geração de caixas) e das etiquetas.
"""
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, User
from django.urls import reverse
from django.utils import timezone

from .etiquetas import codigo_barras_svg, conteudo_qr_caixa, qrcode_svg
from .models import (
    Armazenamento,
    Caixa,
    Classificacao,
    Desembarque,
    Embarcacao,
    Especie,
    FechamentoTunel,
    LoteProduto,
    Pesagem,
    Produto,
)
from .services import (
    OperacaoBloqueada,
    extrair_numero_caixa,
    gerar_caixas,
    registrar_entrada_camara,
    tuneis_abertos,
)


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
def classificacao(db):
    return Classificacao.objects.create(grupo='INTEIRO', descricao='1 a 2 kg')


@pytest.fixture
def tunel(db):
    return Armazenamento.objects.create(nome_local='Túnel 1', tipo='TU')


@pytest.fixture
def camara(db):
    return Armazenamento.objects.create(nome_local='Câmara 1', tipo='CF')


@pytest.fixture
def produto(especie, classificacao):
    return Produto.objects.create(codigo='PA-INT-20', descricao='Pescada Amarela Inteira', especie=especie,
                                  classificacao=classificacao, embalagem='Caixa 20 kg',
                                  peso_nominal_kg=Decimal('20'), validade_dias=365)


@pytest.fixture
def usuario(db):
    return User.objects.create_user('op', password='senha123')


@pytest.fixture
def admin_client(client, db):
    User.objects.create_superuser('admin', password='senha123')
    client.login(username='admin', password='senha123')
    return client


def processar(lote, kg, tunel=None, classificacao=None, entrada='300'):
    """Cria pesagem de entrada + pós (salão) para o lote."""
    agora = timezone.now()
    if not lote.pesagens.filter(tipo='ENT').exists():
        Pesagem.objects.create(lote=lote, tipo='ENT', data_hora=agora, especie=lote.especie, peso_bruto=Decimal(entrada))
    return Pesagem.objects.create(lote=lote, tipo='POS', data_hora=agora, especie=lote.especie,
                                  peso_bruto=Decimal(kg), tunel=tunel, classificacao=classificacao,
                                  quantidade_recipientes=3)


# ── TÚNEL ───────────────────────────────────────────────────────────────────

def test_tuneis_abertos(lote, tunel, classificacao):
    processar(lote, '100', tunel, classificacao)
    assert tuneis_abertos(lote) == [tunel]
    FechamentoTunel.objects.create(lote=lote, tunel=tunel, data_hora=timezone.now())
    assert tuneis_abertos(lote) == []


def test_painel_mostra_lotes_abertos_com_totais(admin_client, lote, tunel, classificacao):
    processar(lote, '100', tunel, classificacao)
    processar(lote, '50', tunel, classificacao)
    ctx = admin_client.get(reverse('core:painel_tunel')).context
    assert len(ctx['tuneis']) == 1
    t = ctx['tuneis'][0]
    assert (t['qtd'], t['kg']) == (6, Decimal('150'))
    assert t['lotes'][0]['classificacoes'][0]['nome'] == 'Inteiro 1 a 2 kg'
    assert ctx['total_kg'] == Decimal('150')


def test_painel_separa_abertos_e_fechados(admin_client, lote, tunel, classificacao):
    processar(lote, '100', tunel, classificacao)
    FechamentoTunel.objects.create(lote=lote, tunel=tunel, data_hora=timezone.now())
    url = reverse('core:painel_tunel')
    assert admin_client.get(url).context['tuneis'] == []
    assert len(admin_client.get(url, {'status': 'fechados'}).context['tuneis']) == 1
    assert len(admin_client.get(url, {'status': 'todos'}).context['tuneis']) == 1


def test_painel_filtra_periodo(admin_client, lote, tunel, classificacao):
    processar(lote, '100', tunel, classificacao)
    ctx = admin_client.get(reverse('core:painel_tunel'), {'inicio': '2000-01-01', 'fim': '2000-01-02'}).context
    assert ctx['tuneis'] == []


def test_fechar_lote_pela_tela(admin_client, lote, tunel, classificacao):
    processar(lote, '100', tunel, classificacao)
    resp = admin_client.post(reverse('core:fechar_tunel'), {
        'lote': lote.pk, 'tunel': tunel.pk, 'temperatura_final_c': '-18.5', 'next': '/tunel/?status=todos',
    })
    assert resp.url == '/tunel/?status=todos'
    f = FechamentoTunel.objects.get()
    assert f.temperatura_final_c == Decimal('-18.5')


def test_fechar_ignora_next_externo(admin_client, lote, tunel, classificacao):
    processar(lote, '100', tunel, classificacao)
    resp = admin_client.post(reverse('core:fechar_tunel'), {
        'lote': lote.pk, 'tunel': tunel.pk, 'next': 'https://site-malicioso.com/',
    })
    assert resp.url == reverse('core:painel_tunel')


def test_fiscal_ve_painel_mas_nao_fecha(client, lote, tunel, classificacao):
    user = User.objects.create_user('fiscal', password='senha123')
    user.groups.add(Group.objects.get(name='Fiscal'))
    client.login(username='fiscal', password='senha123')
    processar(lote, '100', tunel, classificacao)
    resp = client.get(reverse('core:painel_tunel'))
    assert resp.status_code == 200 and not resp.context['pode_fechar']
    assert client.post(reverse('core:fechar_tunel'), {'lote': lote.pk, 'tunel': tunel.pk}).status_code == 403


# ── EMBALAGEM (regras) ──────────────────────────────────────────────────────

def test_gerar_caixas_cria_quantidade_pedida(lote, produto, usuario):
    caixas = gerar_caixas(lote, produto, 5, Decimal('20'), date(2026, 11, 18), usuario)
    assert len(caixas) == 5
    assert len({c.numero for c in caixas}) == 5
    assert all(c.status == Caixa.STATUS_EMBALADA for c in caixas)
    assert caixas[0].data_validade == date(2027, 11, 18)


def test_embalar_bloqueia_lote_em_tunel_aberto(lote, produto, tunel, classificacao, usuario):
    processar(lote, '200', tunel, classificacao)
    with pytest.raises(OperacaoBloqueada, match='túnel aberto'):
        gerar_caixas(lote, produto, 1, Decimal('20'), date.today(), usuario)


def test_embalar_bloqueia_especie_diferente(lote, classificacao, usuario):
    outra = Especie.objects.create(nome_comum='Pargo', nome_cientifico='Lutjanus purpureus')
    produto_pargo = Produto.objects.create(codigo='PG', descricao='Pargo', especie=outra,
                                           embalagem='Cx', peso_nominal_kg=20)
    with pytest.raises(OperacaoBloqueada, match='mas o lote é de'):
        gerar_caixas(lote, produto_pargo, 1, Decimal('20'), date.today(), usuario)


def test_embalar_bloqueia_excesso_usando_peso_processado(lote, produto, tunel, classificacao, usuario):
    processar(lote, '100', tunel, classificacao)
    FechamentoTunel.objects.create(lote=lote, tunel=tunel, data_hora=timezone.now())
    gerar_caixas(lote, produto, 5, Decimal('20'), date.today(), usuario)       # 100 kg: ok
    gerar_caixas(lote, produto, 1, Decimal('5'), date.today(), usuario)        # 105 kg: dentro dos 5 %
    with pytest.raises(OperacaoBloqueada, match='Excesso de embalagem'):
        gerar_caixas(lote, produto, 1, Decimal('0.1'), date.today(), usuario)  # 105,1 kg


def test_embalar_sem_salao_usa_peso_do_lote(lote, produto, usuario):
    # lote de 287 kg sem pesagem pós: limite 301,35 kg
    gerar_caixas(lote, produto, 15, Decimal('20'), date.today(), usuario)  # 300 kg
    with pytest.raises(OperacaoBloqueada, match='Excesso'):
        gerar_caixas(lote, produto, 1, Decimal('20'), date.today(), usuario)


def test_caixa_baixada_nao_conta_no_embalado(lote, produto, usuario):
    caixas = gerar_caixas(lote, produto, 14, Decimal('20'), date.today(), usuario)  # 280 kg
    Caixa.objects.filter(pk=caixas[0].pk).update(status=Caixa.STATUS_BAIXADA)
    gerar_caixas(lote, produto, 1, Decimal('20'), date.today(), usuario)  # 280 kg contando


def test_embalar_lote_expedido_bloqueado(lote, produto, usuario):
    lote.status_estoque = 'E'
    lote.save()
    with pytest.raises(OperacaoBloqueada, match='expedido'):
        gerar_caixas(lote, produto, 1, Decimal('20'), date.today(), usuario)


def test_quantidade_fora_do_limite(lote, produto, usuario):
    with pytest.raises(OperacaoBloqueada, match='entre 1 e 500'):
        gerar_caixas(lote, produto, 0, Decimal('20'), date.today(), usuario)


# ── EMBALAGEM (telas) ───────────────────────────────────────────────────────

def test_inicio_abre_lote_pelo_qr(admin_client, lote):
    resp = admin_client.get(reverse('core:embalagem_inicio'), {'codigo': lote.codigo_lote})
    assert resp.url == reverse('core:embalar_lote', args=[lote.pk])


def test_form_so_lista_produtos_da_especie_do_lote(admin_client, lote, produto):
    outra = Especie.objects.create(nome_comum='Pargo', nome_cientifico='Lutjanus purpureus')
    Produto.objects.create(codigo='PG', descricao='Pargo', especie=outra, embalagem='Cx', peso_nominal_kg=20)
    form = admin_client.get(reverse('core:embalar_lote', args=[lote.pk])).context['form']
    assert list(form.fields['produto'].queryset) == [produto]


def test_post_gera_caixas_e_vai_para_etiquetas(admin_client, lote, produto):
    resp = admin_client.post(reverse('core:embalar_lote', args=[lote.pk]), {
        'produto': produto.pk, 'quantidade': 3, 'peso_liquido': '20', 'data_fabricacao': '2026-11-18',
    })
    ids = ','.join(str(pk) for pk in Caixa.objects.order_by('numero').values_list('pk', flat=True))
    assert resp.url == f"{reverse('core:imprimir_etiquetas')}?ids={ids}"
    assert Caixa.objects.filter(created_by__username='admin').count() == 3


def test_post_bloqueado_mostra_erro_sem_criar(admin_client, lote, produto, tunel, classificacao):
    processar(lote, '100', tunel, classificacao)
    resp = admin_client.post(reverse('core:embalar_lote', args=[lote.pk]), {
        'produto': produto.pk, 'quantidade': 1, 'peso_liquido': '20', 'data_fabricacao': '2026-11-18',
    })
    assert resp.status_code == 200
    assert not Caixa.objects.exists()


def test_fiscal_nao_embala(client, lote):
    user = User.objects.create_user('fiscal', password='senha123')
    user.groups.add(Group.objects.get(name='Fiscal'))
    client.login(username='fiscal', password='senha123')
    assert client.get(reverse('core:embalar_lote', args=[lote.pk])).status_code == 403


# ── ETIQUETAS ───────────────────────────────────────────────────────────────

def test_codigo_barras_e_qr_sao_svg():
    assert codigo_barras_svg('0000000001').startswith('<svg')
    assert qrcode_svg('teste').startswith('<svg')


def test_qr_contem_dados_e_leitura_extrai_numero(lote, produto, usuario):
    caixa = gerar_caixas(lote, produto, 1, Decimal('19.5'), date(2026, 11, 18), usuario)[0]
    texto = conteudo_qr_caixa(caixa)
    assert texto.startswith(f'CX:{caixa.numero}|LT:20261118-RGP001-0001|PR:PA-INT-20|PL:19.500')
    assert extrair_numero_caixa(texto) == caixa.numero
    assert extrair_numero_caixa(f'  {caixa.numero}  ') == caixa.numero


def test_camara_aceita_leitura_do_qr(lote, produto, camara, usuario):
    caixa = gerar_caixas(lote, produto, 1, Decimal('20'), date.today(), usuario)[0]
    registrar_entrada_camara(conteudo_qr_caixa(caixa), camara, usuario)
    caixa.refresh_from_db()
    assert caixa.status == Caixa.STATUS_ESTOQUE


def test_pagina_de_etiquetas(admin_client, lote, produto, usuario, settings):
    settings.ETIQUETA_SIF = '1234'
    caixas = gerar_caixas(lote, produto, 2, Decimal('20'), date(2026, 11, 18), usuario)
    resp = admin_client.get(reverse('core:imprimir_etiquetas'), {'ids': f'{caixas[0].pk},{caixas[1].pk}'})
    html = resp.content.decode()
    assert resp.status_code == 200
    assert html.count('class="etiqueta"') == 2
    assert 'Cynoscion acoupa' in html and '18/11/2027' in html and 'SIF' in html
    assert 'Conservar congelado' in html
    assert '<svg' in html and '&lt;svg' not in html  # SVG não pode sair escapado


def test_etiquetas_por_lote_e_sem_parametro(admin_client, lote, produto, usuario):
    gerar_caixas(lote, produto, 2, Decimal('20'), date.today(), usuario)
    url = reverse('core:imprimir_etiquetas')
    assert admin_client.get(url, {'lote': lote.pk}).content.decode().count('class="etiqueta"') == 2
    assert admin_client.get(url).status_code == 404


def test_grupos_tem_permissao_de_fechar_e_embalar(db):
    operador = Group.objects.get(name='Operador')
    assert operador.permissions.filter(codename='add_fechamentotunel').exists()
    assert operador.permissions.filter(codename='add_caixa').exists()
