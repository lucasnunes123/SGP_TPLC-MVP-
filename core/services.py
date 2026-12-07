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
    Remessa,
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


def tuneis_abertos(lote):
    """Túneis que receberam o lote (pesagem pós) e ainda não foram fechados para ele."""
    from .models import Armazenamento
    com_pesagem = Pesagem.objects.filter(lote=lote, tipo=Pesagem.TIPO_POS, tunel__isnull=False).values('tunel')
    fechados = FechamentoTunel.objects.filter(lote=lote).values('tunel')
    return list(Armazenamento.objects.filter(pk__in=com_pesagem).exclude(pk__in=fechados))


# ── EMBALAGEM ───────────────────────────────────────────────────────────────

# Margem sobre o peso do lote: o glaciamento (camada de gelo) e a precisão de
# balanças diferentes fazem o peso embalado passar um pouco do pesado no salão.
TOLERANCIA_EMBALAGEM = Decimal('0.05')
MAX_CAIXAS_POR_VEZ = 500


def peso_base_embalagem(lote):
    """Quanto o lote tem para embalar: o processado no salão ou, sem salão, o peso do lote."""
    return lote.peso_processado_kg or Decimal(lote.peso_liquido)


def peso_embalado(lote):
    return (
        lote.caixas.exclude(status=Caixa.STATUS_BAIXADA).aggregate(t=Sum('peso_liquido'))['t']
        or Decimal('0')
    )


@transaction.atomic
def gerar_caixas(lote, produto, quantidade, peso_liquido, data_fabricacao, usuario):
    """Cria `quantidade` caixas do mesmo produto e peso. Devolve a lista criada."""
    # Trava o lote: duas estações embalando o mesmo lote não passam juntas do limite
    lote = LoteProduto.objects.select_for_update().get(pk=lote.pk)
    peso_liquido = Decimal(peso_liquido)

    if lote.status_estoque == 'E':
        raise OperacaoBloqueada(f'Lote {lote} já foi expedido.')
    if not 1 <= quantidade <= MAX_CAIXAS_POR_VEZ:
        raise OperacaoBloqueada(f'Quantidade deve ser entre 1 e {MAX_CAIXAS_POR_VEZ} caixas.')
    if peso_liquido <= 0:
        raise OperacaoBloqueada('Peso por caixa deve ser maior que zero.')
    if not produto.ativo:
        raise OperacaoBloqueada(f'Produto {produto} está inativo.')
    if produto.especie_id != lote.especie_id:
        raise OperacaoBloqueada(f'Produto {produto} é de {produto.especie}, mas o lote é de {lote.especie}.')

    abertos = tuneis_abertos(lote)
    if abertos:
        nomes = ', '.join(str(t) for t in abertos)
        raise OperacaoBloqueada(f'Lote {lote} ainda está em túnel aberto ({nomes}). Feche o túnel antes de embalar.')

    base = peso_base_embalagem(lote)
    ja_embalado = peso_embalado(lote)
    novo_total = ja_embalado + peso_liquido * quantidade
    limite = base * (1 + TOLERANCIA_EMBALAGEM)
    if novo_total > limite:
        disponivel = max(base - ja_embalado, Decimal('0'))
        raise OperacaoBloqueada(
            f'Excesso de embalagem: o lote tem {base:.3f} kg e já foram embalados {ja_embalado:.3f} kg. '
            f'Restam {disponivel:.3f} kg; estas caixas somam {peso_liquido * quantidade:.3f} kg.'
        )

    return [
        Caixa.objects.create(
            lote=lote, produto=produto, peso_liquido=peso_liquido,
            data_fabricacao=data_fabricacao, created_by=usuario,
        )
        for _ in range(quantidade)
    ]


def extrair_numero_caixa(texto_lido):
    """
    O leitor pode ler o código de barras (só o número) ou o QR da etiqueta
    ('CX:0000000001|LT:...'). Devolve sempre só o número da caixa.
    """
    texto = (texto_lido or '').strip()
    for parte in texto.split('|'):
        if parte.upper().startswith('CX:'):
            return parte[3:].strip()
    return texto


# ── CÂMARA FRIA ─────────────────────────────────────────────────────────────

def _buscar_caixa_travada(numero):
    numero = extrair_numero_caixa(numero)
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
    pedido = leitura.item.pedido
    leitura.delete()
    caixa.status = Caixa.STATUS_ESTOQUE
    caixa.save(update_fields=['status', 'updated_at'])
    # Sem nenhuma leitura, o pedido volta a "Aberto" (e pode ser editado de novo)
    if not LeituraExpedicao.objects.filter(item__pedido=pedido).exists():
        pedido.status = Pedido.STATUS_ABERTO
        pedido.save(update_fields=['status', 'updated_at'])


@transaction.atomic
def concluir_expedicao(pedido, usuario, nota_fiscal_saida, dados_transporte, data_hora_saida=None,
                       tipo_veiculo='', placa_veiculo='', numero_lacre=''):
    """
    Fecha a carga: cria a Remessa (NF, transporte, lacre) com os lotes das
    caixas embarcadas e marca o pedido como expedido. Lotes que não têm mais
    caixas em estoque/embaladas passam a 'Expedido'.
    """
    pedido = Pedido.objects.select_for_update().select_related('cliente').get(pk=pedido.pk)
    if pedido.status != Pedido.STATUS_SEPARACAO:
        raise OperacaoBloqueada(
            f'Pedido {pedido.numero} está "{pedido.get_status_display()}"; só pedidos em separação podem ser concluídos.'
        )
    leituras = LeituraExpedicao.objects.filter(item__pedido=pedido)
    if not leituras.exists():
        raise OperacaoBloqueada('Nenhuma caixa foi lida neste pedido.')

    remessa = Remessa.objects.create(
        data_hora_saida=data_hora_saida or timezone.now(),
        destinatario_sif=pedido.cliente.estabelecimento_sif,
        nome_comprador=pedido.cliente.nome,
        nota_fiscal_saida=nota_fiscal_saida,
        dados_transporte=dados_transporte,
        tipo_veiculo=tipo_veiculo,
        placa_veiculo=placa_veiculo,
        numero_lacre=numero_lacre,
        created_by=usuario,
    )
    lote_ids = set(leituras.values_list('caixa__lote_id', flat=True))
    remessa.lotes.set(lote_ids)

    esgotados = (
        LoteProduto.objects.filter(pk__in=lote_ids)
        .exclude(caixas__status__in=[Caixa.STATUS_EMBALADA, Caixa.STATUS_ESTOQUE])
    )
    esgotados.update(status_estoque='E')

    pedido.status = Pedido.STATUS_EXPEDIDO
    pedido.remessa = remessa
    pedido.save(update_fields=['status', 'remessa', 'updated_at'])
    return remessa


@transaction.atomic
def cancelar_pedido(pedido):
    pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
    if pedido.status not in (Pedido.STATUS_ABERTO, Pedido.STATUS_SEPARACAO):
        raise OperacaoBloqueada(f'Pedido {pedido.numero} está "{pedido.get_status_display()}" e não pode ser cancelado.')
    if LeituraExpedicao.objects.filter(item__pedido=pedido).exists():
        raise OperacaoBloqueada('Há caixas lidas neste pedido. Estorne as leituras antes de cancelar.')
    pedido.status = Pedido.STATUS_CANCELADO
    pedido.save(update_fields=['status', 'updated_at'])
    return pedido


def estoque_disponivel_por_produto(produto_ids, hoje=None):
    """Caixas em estoque e dentro da validade, por produto: {produto_id: (volumes, kg)}."""
    hoje = hoje or date.today()
    linhas = (
        Caixa.objects.filter(status=Caixa.STATUS_ESTOQUE, produto_id__in=produto_ids, data_validade__gte=hoje)
        .values('produto_id').annotate(volumes=Count('id'), kg=Sum('peso_liquido'))
    )
    return {l['produto_id']: (l['volumes'], l['kg']) for l in linhas}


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
