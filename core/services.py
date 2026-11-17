"""
Regras de negócio do fluxo industrial.

Por que um arquivo separado das views?
- As mesmas regras serão usadas pela tela do navegador, pelo tablet e (no
  futuro) por uma API do leitor de código de barras. Se ficassem na view,
  teriam de ser copiadas.
- Ficam fáceis de testar sem simular requisições HTTP.

Cada bloqueio operacional levanta OperacaoBloqueada com uma mensagem pronta
para mostrar ao operador.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.utils import timezone

from .models import (
    Caixa,
    FechamentoTunel,
    LeituraExpedicao,
    LoteProduto,
    Pedido,
    Pesagem,
    Sequencia,
)


class OperacaoBloqueada(Exception):
    """Erro operacional esperado (caixa duplicada, excesso no pedido etc.)."""


# ── NUMERAÇÃO ───────────────────────────────────────────────────────────────

def proximo_numero(nome, valor_inicial=0):
    """
    Devolve o próximo valor do contador `nome`, sem repetir mesmo com vários
    usuários salvando ao mesmo tempo.

    select_for_update() trava a linha do contador até o fim da transação: o
    segundo usuário espera o primeiro terminar e então lê o valor já somado.
    `valor_inicial` só é usado na primeira vez que o contador é criado.
    """
    with transaction.atomic():
        try:
            seq, _ = Sequencia.objects.select_for_update().get_or_create(
                nome=nome, defaults={'ultimo_valor': valor_inicial},
            )
        except IntegrityError:
            # Outro usuário criou o mesmo contador no mesmo instante: só buscar.
            seq = Sequencia.objects.select_for_update().get(nome=nome)
        seq.ultimo_valor += 1
        seq.save(update_fields=['ultimo_valor'])
        return seq.ultimo_valor


def gerar_codigo_lote(origem, data=None):
    """
    Formato AAAAMMDD-ORIGEM-NNNN. ORIGEM = RGP da embarcação (20260706-RGP001-0003)
    ou F + id do fornecedor na chegada por caminhão (20260706-F0007-0001).
    `origem` aceita uma Embarcacao ou o texto pronto (Desembarque.identificador_origem).
    `data` = dia do desembarque.
    """
    data = data or date.today()
    identificador = getattr(origem, 'rgp', origem)
    prefixo = f"{data:%Y%m%d}-{identificador}"
    # valor_inicial: respeita lotes criados antes da existência do contador
    existentes = LoteProduto.objects.filter(codigo_lote__startswith=prefixo).count()
    sequencia = proximo_numero(f"lote:{prefixo}", valor_inicial=existentes)
    return f"{prefixo}-{sequencia:04d}"


def gerar_numero_caixa():
    """10 dígitos numéricos: curto e compacto no código de barras (Code128-C)."""
    return f"{proximo_numero('caixa'):010d}"


# ── PESAGEM ─────────────────────────────────────────────────────────────────

def registrar_pesagem(pesagem, usuario):
    """
    Grava uma pesagem já validada pelo formulário (peso, tara etc.), aplicando
    as regras de sequência do processo.
    """
    lote = pesagem.lote
    if lote.status_estoque == 'E':
        raise OperacaoBloqueada(f'Lote {lote} já foi expedido; não aceita novas pesagens.')
    if pesagem.tipo == Pesagem.TIPO_POS:
        if not lote.pesagens.filter(tipo=Pesagem.TIPO_ENTRADA).exists():
            raise OperacaoBloqueada(
                f'Registre a pesagem de entrada do lote {lote} antes da pesagem pós-processamento.'
            )
        if pesagem.tunel_id and FechamentoTunel.objects.filter(lote=lote, tunel=pesagem.tunel).exists():
            raise OperacaoBloqueada(f'O lote {lote} já foi fechado no túnel {pesagem.tunel}.')
    pesagem.created_by = usuario
    pesagem.save()
    return pesagem


@transaction.atomic
def excluir_pesagem(pesagem):
    """Remove uma pesagem lançada errada, desde que não quebre a sequência."""
    lote = pesagem.lote
    if pesagem.tunel_id and FechamentoTunel.objects.filter(lote=lote, tunel=pesagem.tunel).exists():
        raise OperacaoBloqueada('Túnel já fechado para este lote; a pesagem não pode mais ser excluída.')
    if pesagem.tipo == Pesagem.TIPO_ENTRADA:
        outras_entradas = lote.pesagens.filter(tipo=Pesagem.TIPO_ENTRADA).exclude(pk=pesagem.pk).exists()
        tem_pos = lote.pesagens.filter(tipo=Pesagem.TIPO_POS).exists()
        if tem_pos and not outras_entradas:
            raise OperacaoBloqueada(
                'Esta é a única pesagem de entrada e já há pesagens pós-processamento. '
                'Exclua as pós-processamento primeiro.'
            )
    pesagem.delete()


# ── TÚNEL DE CONGELAMENTO ───────────────────────────────────────────────────

def fechar_lote_tunel(lote, tunel, usuario, data_hora=None, temperatura_final_c=None):
    if not Pesagem.objects.filter(lote=lote, tunel=tunel, tipo=Pesagem.TIPO_POS).exists():
        raise OperacaoBloqueada(f'O lote {lote} não tem pesagens destinadas ao túnel {tunel}.')
    if FechamentoTunel.objects.filter(lote=lote, tunel=tunel).exists():
        raise OperacaoBloqueada(f'O lote {lote} já foi fechado no túnel {tunel}.')
    return FechamentoTunel.objects.create(
        lote=lote, tunel=tunel, data_hora=data_hora or timezone.now(),
        temperatura_final_c=temperatura_final_c, created_by=usuario,
    )


# ── CÂMARA FRIA ─────────────────────────────────────────────────────────────

def _buscar_caixa_travada(numero):
    numero = (numero or '').strip()
    try:
        return Caixa.objects.select_for_update().select_related('produto', 'local').get(numero=numero)
    except Caixa.DoesNotExist:
        raise OperacaoBloqueada(f'Caixa {numero or "(vazio)"} não encontrada.')


@transaction.atomic
def registrar_entrada_camara(numero, local, usuario, posicao=''):
    """Leitura do código de barras na porta da câmara: EMBALADA → EM ESTOQUE."""
    if local.tipo == 'TU':
        raise OperacaoBloqueada('Túnel de congelamento não é local de estocagem. Escolha uma câmara.')
    caixa = _buscar_caixa_travada(numero)
    if caixa.status == Caixa.STATUS_ESTOQUE:
        raise OperacaoBloqueada(f'Caixa {caixa.numero} já em estoque ({caixa.local}).')
    if caixa.status != Caixa.STATUS_EMBALADA:
        raise OperacaoBloqueada(f'Caixa {caixa.numero} está "{caixa.get_status_display()}" e não pode entrar na câmara.')

    caixa.status = Caixa.STATUS_ESTOQUE
    caixa.local = local
    caixa.posicao = posicao
    caixa.data_entrada_camara = timezone.now()
    caixa.save(update_fields=['status', 'local', 'posicao', 'data_entrada_camara', 'updated_at'])
    return caixa


# ── EXPEDIÇÃO ───────────────────────────────────────────────────────────────

@transaction.atomic
def registrar_leitura_expedicao(pedido, numero, usuario, hoje=None):
    """
    Um 'bip' na carga do caminhão. Valida tudo antes de aceitar a caixa e
    devolve a LeituraExpedicao criada.
    """
    hoje = hoje or date.today()
    pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
    if pedido.status not in (Pedido.STATUS_ABERTO, Pedido.STATUS_SEPARACAO):
        raise OperacaoBloqueada(f'Pedido {pedido.numero} está "{pedido.get_status_display()}" e não aceita leituras.')

    caixa = _buscar_caixa_travada(numero)
    leitura_existente = LeituraExpedicao.objects.filter(caixa=caixa).select_related('item__pedido').first()
    if leitura_existente:
        raise OperacaoBloqueada(f'Caixa {caixa.numero} já lida no pedido {leitura_existente.item.pedido.numero}.')
    if caixa.status != Caixa.STATUS_ESTOQUE:
        raise OperacaoBloqueada(f'Caixa {caixa.numero} não está em estoque ({caixa.get_status_display()}).')
    if caixa.data_validade < hoje:
        raise OperacaoBloqueada(f'Caixa {caixa.numero} vencida em {caixa.data_validade:%d/%m/%Y}.')

    item = pedido.itens.select_for_update().filter(produto=caixa.produto).first()
    if item is None:
        raise OperacaoBloqueada(f'Produto {caixa.produto} não faz parte do pedido {pedido.numero}.')
    if item.leituras.count() >= item.quantidade_caixas:
        raise OperacaoBloqueada(
            f'Quantidade excede o pedido: {caixa.produto} já tem '
            f'{item.quantidade_caixas}/{item.quantidade_caixas} caixas.'
        )

    leitura = LeituraExpedicao.objects.create(item=item, caixa=caixa, created_by=usuario)
    caixa.status = Caixa.STATUS_EXPEDIDA
    caixa.save(update_fields=['status', 'updated_at'])
    if pedido.status == Pedido.STATUS_ABERTO:
        pedido.status = Pedido.STATUS_SEPARACAO
        pedido.save(update_fields=['status', 'updated_at'])
    return leitura


@transaction.atomic
def estornar_leitura_expedicao(leitura):
    """Desfaz um bip errado: a caixa volta ao estoque."""
    caixa = leitura.caixa
    if leitura.item.pedido.status not in (Pedido.STATUS_ABERTO, Pedido.STATUS_SEPARACAO):
        raise OperacaoBloqueada('Pedido já concluído; não é possível estornar leituras.')
    leitura.delete()
    caixa.status = Caixa.STATUS_ESTOQUE
    caixa.save(update_fields=['status', 'updated_at'])


# ── VALIDADE / DASHBOARD ────────────────────────────────────────────────────

FAIXAS_VALIDADE = [
    # (chave, rótulo, dias mínimos, dias máximos, cor)
    ('vencido', 'Vencidas', None, -1, 'vermelho-escuro'),
    ('ate90', 'Até 90 dias', 0, 90, 'vermelho'),
    ('91a180', '91 a 180 dias', 91, 180, 'laranja'),
    ('181a270', '181 a 270 dias', 181, 270, 'verde'),
    ('acima270', 'Acima de 270 dias', 271, None, 'verde'),
]


def resumo_validade(hoje=None):
    """Caixas em estoque por faixa de dias até o vencimento: volumes e kg."""
    hoje = hoje or date.today()
    em_estoque = Caixa.objects.filter(status=Caixa.STATUS_ESTOQUE)
    resultado = []
    for chave, rotulo, minimo, maximo, cor in FAIXAS_VALIDADE:
        qs = em_estoque
        if minimo is not None:
            qs = qs.filter(data_validade__gte=hoje + timedelta(days=minimo))
        if maximo is not None:
            qs = qs.filter(data_validade__lte=hoje + timedelta(days=maximo))
        agg = qs.aggregate(volumes=Count('id'), kg=Sum('peso_liquido'))
        resultado.append({
            'chave': chave, 'rotulo': rotulo, 'cor': cor,
            'volumes': agg['volumes'], 'kg': agg['kg'] or Decimal('0'),
        })
    return resultado


def estoque_por_especie():
    """Resumo da tela inicial: volumes e kg em estoque por espécie."""
    return list(
        Caixa.objects.filter(status=Caixa.STATUS_ESTOQUE)
        .values('produto__especie__nome_comum')
        .annotate(volumes=Count('id'), kg=Sum('peso_liquido'))
        .order_by('-kg')
    )
