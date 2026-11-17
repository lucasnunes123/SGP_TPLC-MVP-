"""
Telas do fluxo industrial (pesagem, rendimento e, nas próximas etapas,
túnel, embalagem, câmara e expedição).

As regras de negócio ficam em services.py; aqui só tratamos a requisição,
chamamos o service e mostramos o resultado.
"""
import csv
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import PesagemForm
from .models import Classificacao, LoteProduto, Pesagem, Recipiente
from .services import OperacaoBloqueada, excluir_pesagem, registrar_pesagem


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

