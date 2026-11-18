"""
Telas do fluxo industrial (pesagem, rendimento e, nas próximas etapas,
túnel, embalagem, câmara e expedição).

As regras de negócio ficam em services.py; aqui só tratamos a requisição,
chamamos o service e mostramos o resultado.
"""
import csv
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Min, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from .etiquetas import codigo_barras_svg, conteudo_qr_caixa, qrcode_svg
from .forms import EmbalagemForm, FecharTunelForm, PesagemForm
from .models import Armazenamento, Caixa, Classificacao, FechamentoTunel, LoteProduto, Pesagem, Recipiente
from .services import (
    OperacaoBloqueada,
    excluir_pesagem,
    fechar_lote_tunel,
    gerar_caixas,
    peso_base_embalagem,
    peso_embalado,
    registrar_pesagem,
    tuneis_abertos,
)

def _num_br(valor, casas):
    """Decimal → texto com vírgula (Excel em português, CSV separado por ';')."""
    if valor is None:
        return ''
    return f'{Decimal(valor):.{casas}f}'.replace('.', ',')


def _percentual(parte, todo):
    if not todo:
        return None
    return (Decimal(parte or 0) / Decimal(todo) * 100).quantize(Decimal('0.01'))


# ── PESAGEM ─────────────────────────────────────────────────────────────────

@login_required
def pesagem_inicio(request):
    """
    Porta de entrada da balança: lê o QR do lote (o leitor 'digita' o código
    e dá Enter) ou aceita o código digitado, e abre a tela de pesagem.
    """
    codigo = request.GET.get('codigo', '').strip()
    tipo = request.GET.get('tipo', Pesagem.TIPO_ENTRADA)
    if tipo not in dict(Pesagem.TIPOS):
        tipo = Pesagem.TIPO_ENTRADA

    if codigo:
        lote = LoteProduto.objects.filter(codigo_lote__iexact=codigo).first()
        if lote:
            return redirect('core:registrar_pesagem', pk=lote.pk, tipo=tipo)
        messages.error(request, f'Lote "{codigo}" não encontrado.')

    lotes_recentes = (
        LoteProduto.objects.filter(status_estoque='N')
        .select_related('especie', 'desembarque__embarcacao', 'desembarque__fornecedor')
        .order_by('-created_at')[:10]
    )
    return render(request, 'core/pesagem_inicio.html', {
        'tipo': tipo,
        'tipos': Pesagem.TIPOS,
        'lotes_recentes': lotes_recentes,
    })


@login_required
@permission_required('core.add_pesagem', raise_exception=True)
def registrar_pesagem_view(request, pk, tipo):
    """
    Tela da balança para um lote. Depois de gravar, volta para a mesma tela
    (formulário limpo, mesma espécie/linha/recipiente) para a próxima pesagem:
    numa descarga o operador pesa dezenas de basquetas em sequência.
    """
    if tipo not in dict(Pesagem.TIPOS):
        raise Http404('Tipo de pesagem inválido.')
    lote = get_object_or_404(LoteProduto.objects.select_related('especie'), pk=pk)

    if request.method == 'POST':
        form = PesagemForm(
            request.POST, request.FILES,
            instance=Pesagem(lote=lote, tipo=tipo, data_hora=timezone.now()),
        )
        if form.is_valid():
            try:
                pesagem = registrar_pesagem(form.save(commit=False), request.user)
            except OperacaoBloqueada as erro:
                form.add_error(None, str(erro))
            else:
                messages.success(
                    request,
                    f'Pesagem gravada: {pesagem.peso_bruto} kg bruto − {pesagem.tara_total} kg tara '
                    f'= {pesagem.peso_liquido} kg líquido.',
                )
                # Repete as escolhas que costumam se manter entre uma pesagem e outra
                repetir = {
                    campo: request.POST.get(campo, '')
                    for campo in ('especie', 'classificacao', 'linha', 'recipiente', 'quantidade_recipientes', 'tunel')
                    if request.POST.get(campo)
                }
                request.session[f'pesagem_ultima_{lote.pk}_{tipo}'] = repetir
                return redirect('core:registrar_pesagem', pk=lote.pk, tipo=tipo)
    else:
        form = PesagemForm(
            instance=Pesagem(lote=lote, tipo=tipo),
            initial=request.session.get(f'pesagem_ultima_{lote.pk}_{tipo}', {}),
        )

    return render(request, 'core/pesagem_form.html', {
        'form': form,
        'lote': lote,
        'tipo': tipo,
        'tipo_display': dict(Pesagem.TIPOS)[tipo],
        'pesagens': lote.pesagens.select_related('especie', 'classificacao', 'recipiente', 'tunel'),
        # tara de cada recipiente, para o JS mostrar o líquido enquanto digita
        'taras': {str(r.pk): str(r.tara_kg) for r in Recipiente.objects.filter(ativo=True)},
    })


@login_required
@permission_required('core.delete_pesagem', raise_exception=True)
@require_POST
def excluir_pesagem_view(request, pk):
    pesagem = get_object_or_404(Pesagem.objects.select_related('lote'), pk=pk)
    lote = pesagem.lote
    try:
        excluir_pesagem(pesagem)
    except OperacaoBloqueada as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, f'Pesagem de {pesagem.peso_liquido} kg excluída.')
    destino = request.POST.get('voltar')
    if destino in dict(Pesagem.TIPOS):
        return redirect('core:registrar_pesagem', pk=lote.pk, tipo=destino)
    return redirect('core:detalhe_lote', pk=lote.pk)


# ── RENDIMENTO ──────────────────────────────────────────────────────────────

SOMA_ENTRADA = Sum('peso_liquido', filter=Q(tipo=Pesagem.TIPO_ENTRADA))
SOMA_PROCESSADO = Sum('peso_liquido', filter=Q(tipo=Pesagem.TIPO_POS))


@login_required
def relatorio_rendimento(request):
    """
    Rendimento = peso processado ÷ peso de entrada, por espécie e por lote.
    Período (?inicio=&fim=) filtra pela data das pesagens. ?csv=1 exporta.
    """
    data_inicio = request.GET.get('inicio', '')
    data_fim = request.GET.get('fim', '')

    pesagens = Pesagem.objects.all()
    if data_inicio:
        pesagens = pesagens.filter(data_hora__date__gte=data_inicio)
    if data_fim:
        pesagens = pesagens.filter(data_hora__date__lte=data_fim)

    por_especie = list(
        pesagens.values('especie__nome_comum')
        .annotate(entrada=SOMA_ENTRADA, processado=SOMA_PROCESSADO)
        .order_by('especie__nome_comum')
    )
    for linha in por_especie:
        linha['rendimento'] = _percentual(linha['processado'], linha['entrada'])

    por_lote = list(
        pesagens.values('lote_id', 'lote__codigo_lote', 'lote__especie__nome_comum')
        .annotate(entrada=SOMA_ENTRADA, processado=SOMA_PROCESSADO)
        .order_by('-lote_id')
    )
    for linha in por_lote:
        linha['rendimento'] = _percentual(linha['processado'], linha['entrada'])

    # Mix do salão: quanto do processado saiu em cada classificação
    por_classificacao = list(
        pesagens.filter(tipo=Pesagem.TIPO_POS)
        .values('especie__nome_comum', 'classificacao__grupo', 'classificacao__descricao')
        .annotate(kg=Sum('peso_liquido'))
        .order_by('especie__nome_comum', '-kg')
    )
    total_processado_especie = {l['especie__nome_comum']: l['processado'] for l in por_especie}
    for linha in por_classificacao:
        linha['percentual'] = _percentual(linha['kg'], total_processado_especie.get(linha['especie__nome_comum']))
        linha['grupo_display'] = dict(Classificacao.GRUPOS).get(linha['classificacao__grupo'], '—')

    total_entrada = sum((l['entrada'] or 0 for l in por_especie), Decimal('0'))
    total_processado = sum((l['processado'] or 0 for l in por_especie), Decimal('0'))
    total_rendimento = _percentual(total_processado, total_entrada)

    if 'csv' in request.GET:
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="rendimento.csv"'
        response.write('﻿')  # BOM para o Excel abrir acentos corretamente
        writer = csv.writer(response, delimiter=';')
        writer.writerow(['Lote', 'Espécie', 'Entrada (kg)', 'Processado (kg)', 'Rendimento (%)'])
        for l in por_lote:
            writer.writerow([
                l['lote__codigo_lote'], l['lote__especie__nome_comum'],
                _num_br(l['entrada'] or 0, 3), _num_br(l['processado'] or 0, 3), _num_br(l['rendimento'], 2),
            ])
        writer.writerow(['TOTAL', '', _num_br(total_entrada, 3), _num_br(total_processado, 3), _num_br(total_rendimento, 2)])
        return response

    return render(request, 'core/relatorio_rendimento.html', {
        'data_inicio': data_inicio,
        'data_fim': data_fim,
        'por_especie': por_especie,
        'por_lote': por_lote,
        'por_classificacao': por_classificacao,
        'total_entrada': total_entrada,
        'total_processado': total_processado,
        'total_rendimento': total_rendimento,
    })



# ── TÚNEL DE CONGELAMENTO ───────────────────────────────────────────────────

FILTROS_STATUS_TUNEL = [('abertos', 'Em congelamento'), ('fechados', 'Fechados'), ('todos', 'Todos')]


def _url_segura(request, url, padrao):
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}):
        return url
    return padrao


@login_required
def painel_tunel(request):
    """
    Lotes em cada túnel, montado a partir das pesagens pós-processamento.
    Um lote está 'aberto' num túnel até alguém registrar o fechamento.
    Filtros: período (data das pesagens), túnel e status.
    """
    data_inicio = request.GET.get('inicio', '')
    data_fim = request.GET.get('fim', '')
    tunel_id = request.GET.get('tunel', '')
    status = request.GET.get('status', 'abertos')
    if status not in dict(FILTROS_STATUS_TUNEL):
        status = 'abertos'

    pesagens = Pesagem.objects.filter(tipo=Pesagem.TIPO_POS, tunel__isnull=False)
    if data_inicio:
        pesagens = pesagens.filter(data_hora__date__gte=data_inicio)
    if data_fim:
        pesagens = pesagens.filter(data_hora__date__lte=data_fim)
    if tunel_id.isdigit():
        pesagens = pesagens.filter(tunel_id=tunel_id)

    linhas = (
        pesagens.values(
            'tunel_id', 'tunel__nome_local', 'lote_id', 'lote__codigo_lote', 'especie__nome_comum',
            'classificacao__grupo', 'classificacao__descricao',
        )
        .annotate(qtd=Sum('quantidade_recipientes'), kg=Sum('peso_liquido'), entrada=Min('data_hora'))
        .order_by('tunel__nome_local', 'entrada')
    )

    fechamentos = {
        (f.lote_id, f.tunel_id): f
        for f in FechamentoTunel.objects.filter(tunel_id__in={l['tunel_id'] for l in linhas})
    }
    grupos = dict(Classificacao.GRUPOS)

    # Monta túnel → lote → classificações
    tuneis = {}
    for l in linhas:
        fechamento = fechamentos.get((l['lote_id'], l['tunel_id']))
        if (status == 'abertos' and fechamento) or (status == 'fechados' and not fechamento):
            continue
        tunel = tuneis.setdefault(l['tunel_id'], {
            'id': l['tunel_id'], 'nome': l['tunel__nome_local'], 'lotes': {}, 'qtd': 0, 'kg': Decimal('0'),
        })
        lote = tunel['lotes'].setdefault(l['lote_id'], {
            'id': l['lote_id'], 'codigo': l['lote__codigo_lote'], 'especie': l['especie__nome_comum'],
            'entrada': l['entrada'], 'fechamento': fechamento, 'classificacoes': [], 'qtd': 0, 'kg': Decimal('0'),
        })
        lote['entrada'] = min(lote['entrada'], l['entrada'])
        lote['classificacoes'].append({
            'nome': f"{grupos.get(l['classificacao__grupo'], '—')} {l['classificacao__descricao'] or ''}".strip(),
            'qtd': l['qtd'], 'kg': l['kg'],
        })
        for alvo in (lote, tunel):
            alvo['qtd'] += l['qtd']
            alvo['kg'] += l['kg']

    tuneis = list(tuneis.values())
    for t in tuneis:
        t['lotes'] = list(t['lotes'].values())

    return render(request, 'core/tunel_painel.html', {
        'tuneis': tuneis,
        'total_qtd': sum(t['qtd'] for t in tuneis),
        'total_kg': sum((t['kg'] for t in tuneis), Decimal('0')),
        'todos_tuneis': Armazenamento.objects.filter(tipo='TU').order_by('nome_local'),
        'filtros_status': FILTROS_STATUS_TUNEL,
        'status': status,
        'tunel_id': tunel_id,
        'data_inicio': data_inicio,
        'data_fim': data_fim,
        'pode_fechar': request.user.has_perm('core.add_fechamentotunel'),
    })


@login_required
@permission_required('core.add_fechamentotunel', raise_exception=True)
@require_POST
def fechar_tunel_view(request):
    voltar = _url_segura(request, request.POST.get('next'), reverse('core:painel_tunel'))
    form = FecharTunelForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Dados inválidos para fechar o túnel.')
        return redirect(voltar)
    lote, tunel = form.cleaned_data['lote'], form.cleaned_data['tunel']
    try:
        fechar_lote_tunel(lote, tunel, request.user,
                          temperatura_final_c=form.cleaned_data['temperatura_final_c'])
    except OperacaoBloqueada as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, f'Lote {lote} fechado no {tunel}. Liberado para embalagem.')
    return redirect(voltar)


# ── EMBALAGEM ───────────────────────────────────────────────────────────────

def _situacao_embalagem(lote):
    """Resumo usado na lista de lotes e na tela de embalagem."""
    base = peso_base_embalagem(lote)
    embalado = peso_embalado(lote)
    abertos = tuneis_abertos(lote)
    return {
        'base': base,
        'embalado': embalado,
        'disponivel': max(base - embalado, Decimal('0')),
        'tuneis_abertos': abertos,
        'pronto': not abertos and base > embalado,
    }


@login_required
def embalagem_inicio(request):
    codigo = request.GET.get('codigo', '').strip()
    if codigo:
        lote = LoteProduto.objects.filter(codigo_lote__iexact=codigo).first()
        if lote:
            return redirect('core:embalar_lote', pk=lote.pk)
        messages.error(request, f'Lote "{codigo}" não encontrado.')

    lotes = list(
        LoteProduto.objects.filter(status_estoque='N')
        .select_related('especie').order_by('-created_at')[:15]
    )
    for lote in lotes:
        lote.situacao = _situacao_embalagem(lote)
    return render(request, 'core/embalagem_inicio.html', {'lotes': lotes})


@login_required
@permission_required('core.add_caixa', raise_exception=True)
def embalar_lote(request, pk):
    lote = get_object_or_404(LoteProduto.objects.select_related('especie'), pk=pk)

    if request.method == 'POST':
        form = EmbalagemForm(request.POST, lote=lote)
        if form.is_valid():
            dados = form.cleaned_data
            try:
                caixas = gerar_caixas(lote, dados['produto'], dados['quantidade'], dados['peso_liquido'],
                                      dados['data_fabricacao'], request.user)
            except OperacaoBloqueada as erro:
                form.add_error(None, str(erro))
            else:
                messages.success(request, f'{len(caixas)} caixa(s) geradas. Imprima as etiquetas.')
                ids = ','.join(str(c.pk) for c in caixas)
                return redirect(f"{reverse('core:imprimir_etiquetas')}?ids={ids}")
    else:
        form = EmbalagemForm(lote=lote, initial={'data_fabricacao': timezone.localdate(), 'quantidade': 1})

    produtos = form.fields['produto'].queryset
    return render(request, 'core/embalagem_form.html', {
        'form': form,
        'lote': lote,
        'situacao': _situacao_embalagem(lote),
        'caixas': lote.caixas.select_related('produto', 'local').order_by('numero'),
        'pesos_nominais': {str(p.pk): str(p.peso_nominal_kg) for p in produtos},
        'sem_produto': not produtos.exists(),
    })


# ── ETIQUETAS ───────────────────────────────────────────────────────────────

@login_required
def imprimir_etiquetas(request):
    """
    Página só com as etiquetas, no tamanho da etiqueta (100 × 70 mm), para
    imprimir pelo navegador. ?ids=1,2,3 (caixas recém-geradas) ou ?lote=<pk>.
    """
    caixas = Caixa.objects.select_related('produto__especie', 'produto__classificacao', 'lote').order_by('numero')
    ids = [i for i in request.GET.get('ids', '').split(',') if i.isdigit()]
    lote_id = request.GET.get('lote', '')
    if ids:
        caixas = caixas.filter(pk__in=ids)
    elif lote_id.isdigit():
        caixas = caixas.filter(lote_id=lote_id).exclude(status=Caixa.STATUS_BAIXADA)
    else:
        raise Http404('Informe as caixas (ids) ou o lote.')

    etiquetas = [
        {
            'caixa': caixa,
            'barras_svg': mark_safe(codigo_barras_svg(caixa.numero)),
            'qr_svg': mark_safe(qrcode_svg(conteudo_qr_caixa(caixa))),
        }
        for caixa in caixas
    ]
    if not etiquetas:
        raise Http404('Nenhuma caixa encontrada.')

    voltar = reverse('core:embalar_lote', args=[etiquetas[0]['caixa'].lote_id])
    return render(request, 'core/etiquetas_caixas.html', {
        'etiquetas': etiquetas,
        'empresa': {
            'nome': settings.ETIQUETA_EMPRESA, 'cnpj': settings.ETIQUETA_CNPJ,
            'sif': settings.ETIQUETA_SIF, 'endereco': settings.ETIQUETA_ENDERECO,
        },
        'voltar': voltar,
    })
