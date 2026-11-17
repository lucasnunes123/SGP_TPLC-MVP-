"""
Testes das telas de pesagem e do relatório de rendimento.
"""
import io
from decimal import Decimal

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import (
    Armazenamento,
    Classificacao,
    Desembarque,
    Embarcacao,
    Especie,
    FechamentoTunel,
    LoteProduto,
    Pesagem,
    Recipiente,
)
from .services import OperacaoBloqueada, excluir_pesagem


# ── FIXTURES ────────────────────────────────────────────────────────────────

@pytest.fixture
def especie(db):
    return Especie.objects.create(nome_comum='Pescada Amarela', nome_cientifico='Cynoscion acoupa')


@pytest.fixture
def lote(especie):
    emb = Embarcacao.objects.create(rgp='RGP001', nome='Barco', categoria='artesanal')
    d = Desembarque.objects.create(embarcacao=emb, especie=especie, quantidade=300,
                                   data_hora=timezone.now(), local='Cais 1')
    return LoteProduto.objects.create(codigo_lote='20261117-RGP001-0001', desembarque=d, especie=especie,
                                      peso_liquido=287, qualidade='FR', status_estoque='N')


@pytest.fixture
def recipiente(db):
    return Recipiente.objects.create(nome='Basqueta', tara_kg=Decimal('2.5'))


@pytest.fixture
def classificacao(db):
    return Classificacao.objects.create(grupo='INTEIRO', descricao='1 a 2 kg')


@pytest.fixture
def tunel(db):
    return Armazenamento.objects.create(nome_local='Túnel 1', tipo='TU')


@pytest.fixture
def admin_client(client, db):
    User.objects.create_superuser('admin', password='senha123')
    client.login(username='admin', password='senha123')
    return client


def cliente_do_grupo(client, nome_grupo):
    user = User.objects.create_user(f'u_{nome_grupo}', password='senha123')
    user.groups.add(Group.objects.get(name=nome_grupo))
    client.login(username=user.username, password='senha123')
    return client


def url_pesagem(lote, tipo):
    return reverse('core:registrar_pesagem', args=[lote.pk, tipo])


def pesar(lote, tipo, bruto, **extra):
    return Pesagem.objects.create(lote=lote, tipo=tipo, data_hora=timezone.now(),
                                  especie=lote.especie, peso_bruto=Decimal(bruto), **extra)


# ── LEITURA DO LOTE ─────────────────────────────────────────────────────────

def test_inicio_abre_lote_pelo_codigo_lido(admin_client, lote):
    resp = admin_client.get(reverse('core:pesagem_inicio'), {'codigo': ' 20261117-rgp001-0001 ', 'tipo': 'POS'})
    assert resp.status_code == 302
    assert resp.url == url_pesagem(lote, 'POS')


def test_inicio_codigo_inexistente_mostra_erro(admin_client, lote):
    resp = admin_client.get(reverse('core:pesagem_inicio'), {'codigo': 'NAO-EXISTE'})
    assert resp.status_code == 200
    assert 'não encontrado' in resp.content.decode()


def test_tipo_invalido_404(admin_client, lote):
    assert admin_client.get(url_pesagem(lote, 'XYZ')).status_code == 404


# ── FORMULÁRIO ──────────────────────────────────────────────────────────────

def test_entrada_nao_mostra_tunel_e_pos_mostra(admin_client, lote):
    assert 'tunel' not in admin_client.get(url_pesagem(lote, 'ENT')).context['form'].fields
    assert 'tunel' in admin_client.get(url_pesagem(lote, 'POS')).context['form'].fields


def test_especie_do_lote_vem_preenchida(admin_client, lote):
    form = admin_client.get(url_pesagem(lote, 'ENT')).context['form']
    assert form.initial['especie'] == lote.especie_id


def test_grava_pesagem_de_entrada_e_lembra_escolhas(admin_client, lote, recipiente):
    resp = admin_client.post(url_pesagem(lote, 'ENT'), {
        'especie': lote.especie_id, 'recipiente': recipiente.pk, 'quantidade_recipientes': 4,
        'peso_bruto': '110.000', 'linha': 'Linha 2',
    })
    assert resp.status_code == 302
    p = Pesagem.objects.get()
    assert (p.tipo, p.peso_liquido, p.tara_total) == ('ENT', Decimal('100.000'), Decimal('10.000'))
    assert p.created_by.username == 'admin'

    # Próxima pesagem: recipiente, quantidade e linha já vêm preenchidos
    resp = admin_client.get(url_pesagem(lote, 'ENT'))
    assert resp.context['form'].initial['recipiente'] == str(recipiente.pk)
    assert resp.context['form'].initial['linha'] == 'Linha 2'
    assert 'Pesagem gravada' in resp.content.decode()


def test_bruto_menor_que_tara_nao_grava(admin_client, lote, recipiente):
    resp = admin_client.post(url_pesagem(lote, 'ENT'), {
        'especie': lote.especie_id, 'recipiente': recipiente.pk, 'quantidade_recipientes': 4, 'peso_bruto': '5',
    })
    assert resp.status_code == 200
    assert 'maior que a tara' in resp.content.decode()
    assert not Pesagem.objects.exists()


def test_pos_sem_entrada_e_bloqueada(admin_client, lote, classificacao, tunel):
    resp = admin_client.post(url_pesagem(lote, 'POS'), {
        'especie': lote.especie_id, 'classificacao': classificacao.pk, 'quantidade_recipientes': 1,
        'peso_bruto': '50', 'tunel': tunel.pk,
    })
    assert resp.status_code == 200
    assert 'pesagem de entrada' in resp.content.decode()
    assert not Pesagem.objects.exists()


def test_pos_exige_classificacao(admin_client, lote):
    pesar(lote, 'ENT', '100')
    resp = admin_client.post(url_pesagem(lote, 'POS'), {
        'especie': lote.especie_id, 'quantidade_recipientes': 1, 'peso_bruto': '50',
    })
    assert resp.status_code == 200
    assert 'classificacao' in resp.context['form'].errors


def test_pos_em_tunel_ja_fechado_e_bloqueada(admin_client, lote, classificacao, tunel):
    pesar(lote, 'ENT', '100')
    pesar(lote, 'POS', '90', tunel=tunel, classificacao=classificacao)
    FechamentoTunel.objects.create(lote=lote, tunel=tunel, data_hora=timezone.now())
    resp = admin_client.post(url_pesagem(lote, 'POS'), {
        'especie': lote.especie_id, 'classificacao': classificacao.pk, 'quantidade_recipientes': 1,
        'peso_bruto': '5', 'tunel': tunel.pk,
    })
    assert 'já foi fechado' in resp.content.decode()
    assert Pesagem.objects.count() == 2


def test_lote_expedido_nao_aceita_pesagem(admin_client, lote):
    lote.status_estoque = 'E'
    lote.save()
    resp = admin_client.post(url_pesagem(lote, 'ENT'), {
        'especie': lote.especie_id, 'quantidade_recipientes': 1, 'peso_bruto': '10',
    })
    assert 'expedido' in resp.content.decode()
    assert not Pesagem.objects.exists()


def test_grava_foto_da_camera(admin_client, lote, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    buffer = io.BytesIO()
    Image.new('RGB', (2, 2)).save(buffer, format='JPEG')
    foto = SimpleUploadedFile('foto.jpg', buffer.getvalue(), content_type='image/jpeg')
    resp = admin_client.post(url_pesagem(lote, 'ENT'), {
        'especie': lote.especie_id, 'quantidade_recipientes': 1, 'peso_bruto': '10', 'foto': foto,
    })
    assert resp.status_code == 302
    assert Pesagem.objects.get().foto.name.startswith('pesagens/')


# ── PERMISSÕES ──────────────────────────────────────────────────────────────

def test_fiscal_nao_pode_pesar(client, lote):
    cliente_do_grupo(client, 'Fiscal')
    assert client.get(url_pesagem(lote, 'ENT')).status_code == 403


def test_operador_pode_pesar_mas_nao_excluir(client, lote):
    cliente_do_grupo(client, 'Operador')
    assert client.get(url_pesagem(lote, 'ENT')).status_code == 200
    p = pesar(lote, 'ENT', '100')
    assert client.post(reverse('core:excluir_pesagem', args=[p.pk])).status_code == 403
    assert Pesagem.objects.exists()


# ── EXCLUSÃO ────────────────────────────────────────────────────────────────

def test_excluir_pesagem_volta_para_balanca(admin_client, lote):
    p = pesar(lote, 'ENT', '100')
    resp = admin_client.post(reverse('core:excluir_pesagem', args=[p.pk]), {'voltar': 'ENT'})
    assert resp.url == url_pesagem(lote, 'ENT')
    assert not Pesagem.objects.exists()


def test_excluir_unica_entrada_com_pos_e_bloqueado(lote, classificacao):
    entrada = pesar(lote, 'ENT', '100')
    pesar(lote, 'POS', '90', classificacao=classificacao)
    with pytest.raises(OperacaoBloqueada, match='única pesagem de entrada'):
        excluir_pesagem(entrada)


def test_excluir_pesagem_de_tunel_fechado_e_bloqueado(lote, classificacao, tunel):
    pesar(lote, 'ENT', '100')
    pos = pesar(lote, 'POS', '90', tunel=tunel, classificacao=classificacao)
    FechamentoTunel.objects.create(lote=lote, tunel=tunel, data_hora=timezone.now())
    with pytest.raises(OperacaoBloqueada, match='Túnel já fechado'):
        excluir_pesagem(pos)


# ── DETALHE E RELATÓRIO ─────────────────────────────────────────────────────

def test_detalhe_lote_mostra_rendimento(admin_client, lote, classificacao):
    pesar(lote, 'ENT', '287')
    pesar(lote, 'POS', '261', classificacao=classificacao)
    html = admin_client.get(reverse('core:detalhe_lote', args=[lote.pk])).content.decode()
    assert 'Pesagens e Rendimento' in html
    assert '90,94 %' in html


def test_relatorio_rendimento_por_especie_e_classificacao(admin_client, lote, classificacao):
    pesar(lote, 'ENT', '287')
    pesar(lote, 'POS', '261', classificacao=classificacao)
    ctx = admin_client.get(reverse('core:relatorio_rendimento')).context
    assert ctx['total_rendimento'] == Decimal('90.94')
    especie = ctx['por_especie'][0]
    assert (especie['entrada'], especie['processado']) == (Decimal('287'), Decimal('261'))
    assert ctx['por_classificacao'][0]['percentual'] == Decimal('100.00')
    assert ctx['por_classificacao'][0]['grupo_display'] == 'Inteiro'


def test_relatorio_rendimento_filtra_periodo(admin_client, lote):
    pesar(lote, 'ENT', '287')
    ctx = admin_client.get(reverse('core:relatorio_rendimento'), {'inicio': '2000-01-01', 'fim': '2000-01-31'}).context
    assert ctx['por_especie'] == [] and ctx['total_rendimento'] is None


def test_relatorio_rendimento_csv(admin_client, lote, classificacao):
    pesar(lote, 'ENT', '287')
    pesar(lote, 'POS', '261', classificacao=classificacao)
    resp = admin_client.get(reverse('core:relatorio_rendimento'), {'csv': '1'})
    assert resp['Content-Type'].startswith('text/csv')
    conteudo = resp.content.decode('utf-8-sig')
    assert conteudo.startswith('Lote;Espécie;')
    assert '20261117-RGP001-0001;Pescada Amarela;287,000;261,000;90,94' in conteudo
    assert 'TOTAL;;287,000;261,000;90,94' in conteudo
