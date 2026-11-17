import base64
import csv
import io
import json
from datetime import date

import qrcode
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import (
    AtracacaoForm,
    DesatracacaoForm,
    DesembarqueForm,
    DocumentoForm,
    LoteGeradoFormSet,
    LoteInicialForm,
    MovimentacaoEstoqueForm,
    ProcessamentoForm,
    RemessaForm,
    TripulanteFormSet,
)
from .models import Atracacao, Desembarque, LoteProduto, Processamento, Remessa
from .services import gerar_codigo_lote


def _gerar_codigo_lote(origem, data=None):
    """Mantido por compatibilidade; a regra mora em services.gerar_codigo_lote."""
    return gerar_codigo_lote(origem, data)


def _gerar_qrcode_base64(texto):
    """
    Gera um QR Code em memória e devolve como string base64.
    Assim podemos embutir direto no HTML sem salvar arquivo no disco.
    """
    img = qrcode.make(texto)
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    return base64.b64encode(buffer.getvalue()).decode()


@login_required
def listar_desembarques(request):
    """
    Lista todos os desembarques, do mais recente ao mais antigo.
    Aceita ?data=YYYY-MM-DD na URL para filtrar por dia.
    """
    desembarques = Desembarque.objects.select_related(
        'embarcacao', 'fornecedor', 'especie', 'created_by'
    ).order_by('-data_hora')

    # Filtro opcional por data
    filtro_data = request.GET.get('data', '')
    if filtro_data:
        desembarques = desembarques.filter(data_hora__date=filtro_data)

    return render(request, 'core/desembarque_list.html', {
        'desembarques': desembarques,
        'filtro_data': filtro_data,
    })


@login_required  # redireciona para /accounts/login/ se não estiver autenticado
def registrar_desembarque(request):
    """
    GET  → exibe o formulário em branco
    POST → valida, salva Desembarque + LoteProduto e exibe o QR Code
    """
    if request.method == 'POST':
        form_desembarque = DesembarqueForm(request.POST)
        form_lote = LoteInicialForm(request.POST)

        if form_desembarque.is_valid() and form_lote.is_valid():
            # Salva o Desembarque, mas ainda não confirma no banco (commit=False)
            # para poder preencher created_by antes
            desembarque = form_desembarque.save(commit=False)
            desembarque.created_by = request.user
            desembarque.save()

            # Cria o LoteProduto vinculado ao desembarque recém-criado
            lote = form_lote.save(commit=False)
            lote.desembarque = desembarque
            lote.codigo_lote = _gerar_codigo_lote(
                desembarque.identificador_origem, timezone.localdate(desembarque.data_hora)
            )
            lote.status_estoque = 'N'  # começa "No Estoque"
            lote.created_by = request.user
            lote.save()

            qr_base64 = _gerar_qrcode_base64(lote.codigo_lote)

            return render(request, 'core/desembarque_sucesso.html', {
                'desembarque': desembarque,
                'lote': lote,
                'qr_base64': qr_base64,
            })
    else:
        # GET: formulários em branco
        form_desembarque = DesembarqueForm()
        form_lote = LoteInicialForm()

    return render(request, 'core/desembarque_form.html', {
        'form_desembarque': form_desembarque,
        'form_lote': form_lote,
    })


# ── ATRACAÇÃO ────────────────────────────────────────────────────────────────

@login_required
def listar_atracacoes(request):
    """
    Lista atracações, da mais recente à mais antiga.
    Aceita ?status=atracada para filtrar só embarcações ainda no cais.
    """
    atracacoes = Atracacao.objects.select_related('embarcacao').order_by('-data_hora_atracacao')

    filtro_status = request.GET.get('status', '')
    if filtro_status == 'atracada':
        atracacoes = atracacoes.filter(data_hora_desatracacao__isnull=True)

    return render(request, 'core/atracacao_list.html', {
        'atracacoes': atracacoes,
        'filtro_status': filtro_status,
    })


@login_required
def registrar_atracacao(request):
    """
    GET  → exibe AtracacaoForm + TripulanteFormSet em branco
    POST → valida e salva a Atracacao com sua tripulação
    """
    if request.method == 'POST':
        form = AtracacaoForm(request.POST)
        formset = TripulanteFormSet(request.POST, prefix='tripulantes')

        if form.is_valid() and formset.is_valid():
            atracacao = form.save(commit=False)
            atracacao.created_by = request.user
            atracacao.save()

            for form_tripulante in formset:
                if not form_tripulante.cleaned_data:
                    continue
                tripulante = form_tripulante.save(commit=False)
                tripulante.atracacao = atracacao
                tripulante.created_by = request.user
                tripulante.save()

            return redirect('core:detalhe_atracacao', pk=atracacao.pk)
    else:
        form = AtracacaoForm()
        formset = TripulanteFormSet(prefix='tripulantes')

    return render(request, 'core/atracacao_form.html', {
        'form': form,
        'formset': formset,
    })


@login_required
def detalhe_atracacao(request, pk):
    atracacao = get_object_or_404(
        Atracacao.objects.select_related('embarcacao').prefetch_related('tripulantes', 'desembarques'),
        pk=pk,
    )
    return render(request, 'core/atracacao_detalhe.html', {'atracacao': atracacao})


@login_required
def desatracar(request, pk):
    """Preenche data_hora_desatracacao, encerrando a atracação."""
    atracacao = get_object_or_404(Atracacao, pk=pk)

    if request.method == 'POST':
        form = DesatracacaoForm(request.POST, instance=atracacao)
        if form.is_valid():
            form.save()
            return redirect('core:detalhe_atracacao', pk=atracacao.pk)
    else:
        form = DesatracacaoForm(instance=atracacao)

    return render(request, 'core/desatracacao_form.html', {
        'form': form,
        'atracacao': atracacao,
    })


@login_required
def listar_lotes(request):
    """
    Lista todos os lotes com filtro por status.
    select_related('desembarque__embarcacao') faz JOIN em duas tabelas de uma vez,
    evitando queries extras quando o template acessa lote.desembarque.embarcacao.nome.
    """
    lotes = LoteProduto.objects.select_related(
        'especie', 'desembarque__embarcacao', 'desembarque__fornecedor', 'created_by'
    ).order_by('-created_at')

    filtro_status = request.GET.get('status', '')
    if filtro_status:
        lotes = lotes.filter(status_estoque=filtro_status)

    return render(request, 'core/lote_list.html', {
        'lotes': lotes,
        'filtro_status': filtro_status,
        'opcoes_status': LoteProduto._meta.get_field('status_estoque').choices,
    })


@login_required
def detalhe_lote(request, pk):
    """
    Exibe o histórico completo de um lote: de onde veio, movimentações,
    processamentos e documentos vinculados.

    get_object_or_404: busca LoteProduto com esse pk. Se não existir,
    devolve automaticamente uma página 404 — sem precisar de try/except.

    prefetch_related: usado para relações 1:N (um lote tem N movimentações).
    Diferente do select_related (que faz JOIN), o prefetch faz uma segunda
    query e junta em Python — mais eficiente para listas de relacionados.
    """
    lote = get_object_or_404(
        LoteProduto.objects.select_related(
            'especie', 'desembarque__embarcacao', 'desembarque__fornecedor', 'created_by'
        ).prefetch_related(
            'movimentacoes__local',
            'processamentos_origem__lote_resultado',
            'processamentos_gerados__lote_origem',
            'documentos',
            'pesagens__especie', 'pesagens__classificacao', 'pesagens__recipiente', 'pesagens__tunel',
        ),
        pk=pk,
    )

    return render(request, 'core/lote_detalhe.html', {
        'lote': lote,
        'qr_base64': _gerar_qrcode_base64(lote.codigo_lote),
    })


@login_required
def registrar_movimentacao(request, pk):
    """
    Registra uma movimentação de estoque para o lote identificado por pk.
    Quando o tipo for Saída ('S'), atualiza status_estoque para Expedido ('E').
    """
    lote = get_object_or_404(LoteProduto, pk=pk)

    if request.method == 'POST':
        form = MovimentacaoEstoqueForm(request.POST)
        if form.is_valid():
            mov = form.save(commit=False)
            mov.lote = lote
            mov.created_by = request.user
            mov.save()

            if mov.tipo_movimentacao == 'S':
                lote.status_estoque = 'E'
                lote.save()

            return redirect('core:detalhe_lote', pk=lote.pk)
    else:
        form = MovimentacaoEstoqueForm()

    return render(request, 'core/movimentacao_form.html', {
        'form': form,
        'lote': lote,
    })


@login_required
def registrar_processamento(request, pk):
    """
    Registra um processamento para o lote de origem (pk).
    Cria um Processamento + N LoteProdutos novos (um por linha do formset).

    O formset recebe o prefixo 'lotes' para que seus campos HTML não
    colidam com os campos do ProcessamentoForm na mesma página.
    """
    lote_origem = get_object_or_404(LoteProduto, pk=pk)

    if request.method == 'POST':
        form_proc = ProcessamentoForm(request.POST)
        formset   = LoteGeradoFormSet(request.POST, prefix='lotes')

        if form_proc.is_valid() and formset.is_valid():
            for form_lote in formset:
                # formset pode ter linhas em branco (extra forms não preenchidos)
                # cleaned_data vazio = linha em branco = pula
                if not form_lote.cleaned_data:
                    continue

                lote_gerado = form_lote.save(commit=False)
                lote_gerado.desembarque   = lote_origem.desembarque
                lote_gerado.codigo_lote   = _gerar_codigo_lote(lote_origem.desembarque.identificador_origem)  # data do processamento
                lote_gerado.status_estoque = 'N'
                lote_gerado.created_by    = request.user
                lote_gerado.save()

                Processamento.objects.create(
                    lote_origem       = lote_origem,
                    lote_resultado    = lote_gerado,
                    tipo_processamento = form_proc.cleaned_data['tipo_processamento'],
                    data_hora         = form_proc.cleaned_data['data_hora'],
                    created_by        = request.user,
                )

            # Marca o lote de origem como processado
            lote_origem.status_estoque = 'P'
            lote_origem.save()

            return redirect('core:detalhe_lote', pk=lote_origem.pk)
    else:
        form_proc = ProcessamentoForm()
        formset   = LoteGeradoFormSet(prefix='lotes')

    return render(request, 'core/processamento_form.html', {
        'form_proc':   form_proc,
        'formset':     formset,
        'lote_origem': lote_origem,
    })


@login_required
def listar_remessas(request):
    remessas = Remessa.objects.select_related(
        'destinatario_sif', 'created_by'
    ).order_by('-data_hora_saida')
    return render(request, 'core/remessa_list.html', {'remessas': remessas})


@login_required
def registrar_remessa(request):
    """
    Cria uma Remessa (com seus lotes M2M) e, opcionalmente, um Documento.

    Dois formulários independentes na mesma página — cada um com seu prefix
    para evitar colisão de nomes nos campos HTML.
    O DocumentoForm é opcional: só processa se o operador preencheu tipo_documento.
    """
    if request.method == 'POST':
        form_remessa  = RemessaForm(request.POST, prefix='remessa')
        form_doc      = DocumentoForm(request.POST, prefix='doc')
        criar_doc     = bool(request.POST.get('doc-tipo_documento'))

        remessa_ok = form_remessa.is_valid()
        doc_ok     = (not criar_doc) or form_doc.is_valid()

        if remessa_ok and doc_ok:
            remessa = form_remessa.save(commit=False)
            remessa.created_by = request.user
            remessa.save()
            # save_m2m() precisa ser chamado manualmente após commit=False
            # para salvar a relação ManyToMany (lotes)
            form_remessa.save_m2m()

            # Marca todos os lotes da remessa como Expedidos
            remessa.lotes.update(status_estoque='E')

            if criar_doc and doc_ok:
                doc = form_doc.save(commit=False)
                doc.remessa    = remessa
                doc.created_by = request.user
                doc.save()

            return redirect('core:detalhe_remessa', pk=remessa.pk)
    else:
        form_remessa = RemessaForm(prefix='remessa')
        form_doc     = DocumentoForm(prefix='doc')

    return render(request, 'core/remessa_form.html', {
        'form_remessa': form_remessa,
        'form_doc':     form_doc,
    })


@login_required
def detalhe_remessa(request, pk):
    remessa = get_object_or_404(
        Remessa.objects.select_related(
            'destinatario_sif', 'created_by'
        ).prefetch_related('lotes__especie', 'documentos'),
        pk=pk,
    )
    peso_total_kg = remessa.lotes.aggregate(total=Sum('peso_liquido'))['total'] or 0
    return render(request, 'core/remessa_detalhe.html', {
        'remessa': remessa,
        'peso_total_kg': peso_total_kg,
    })


# ── RELATÓRIOS E DASHBOARD ──────────────────────────────────────────────────

@login_required
def dashboard(request):
    hoje = date.today()

    # aggregate() devolve UM dicionário com o resultado — não um queryset
    kg_estoque = (
        LoteProduto.objects.filter(status_estoque='N')
        .aggregate(total=Sum('peso_liquido'))['total'] or 0
    )

    # annotate() adiciona 'total_kg' a cada linha do queryset (agrupa por espécie)
    kg_por_especie = list(
        LoteProduto.objects
        .values('especie__nome_comum')
        .annotate(total_kg=Sum('peso_liquido'))
        .order_by('-total_kg')[:6]
    )

    return render(request, 'core/dashboard.html', {
        # Lista de tuplas (label, valor, cor) — o template itera para gerar os cards
        'kpis': [
            ('Lotes em Estoque',    LoteProduto.objects.filter(status_estoque='N').count(), '#27ae60'),
            ('kg em Estoque',       f'{kg_estoque:,.0f}',                                   '#2980b9'),
            ('Desembarques Hoje',   Desembarque.objects.filter(data_hora__date=hoje).count(), '#f39c12'),
            ('Remessas este Mês',   Remessa.objects.filter(
                                        data_hora_saida__month=hoje.month,
                                        data_hora_saida__year=hoje.year,
                                    ).count(), '#8e44ad'),
        ],
        # json.dumps converte lista Python → string JSON para o Chart.js ler no JS
        'chart_labels': json.dumps([r['especie__nome_comum'] for r in kg_por_especie]),
        'chart_data':   json.dumps([float(r['total_kg'] or 0) for r in kg_por_especie]),
    })


@login_required
def relatorio_volumes(request):
    """
    Agrupa desembarques por espécie.
    Aceita ?inicio=YYYY-MM-DD&fim=YYYY-MM-DD para filtrar período.
    Aceita ?csv=1 para exportar o resultado como planilha.
    """
    data_inicio = request.GET.get('inicio', '')
    data_fim    = request.GET.get('fim', '')

    qs = Desembarque.objects.all()
    if data_inicio:
        qs = qs.filter(data_hora__date__gte=data_inicio)
    if data_fim:
        qs = qs.filter(data_hora__date__lte=data_fim)

    por_especie = (
        qs.values('especie__nome_comum')
        .annotate(total_desembarques=Count('id'), total_kg=Sum('quantidade'))
        .order_by('-total_kg')
    )
    total_geral = por_especie.aggregate(t=Sum('total_kg'))['t'] or 0

    # Export CSV — devolve um arquivo para download em vez de uma página HTML
    if 'csv' in request.GET:
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="volumes.csv"'
        response.write('﻿')  # BOM para Excel abrir com acentos corretos
        writer = csv.writer(response)
        writer.writerow(['Espécie', 'Desembarques', 'Total kg'])
        for row in por_especie:
            writer.writerow([row['especie__nome_comum'], row['total_desembarques'], row['total_kg']])
        writer.writerow(['TOTAL', '', total_geral])
        return response

    return render(request, 'core/relatorio_volumes.html', {
        'por_especie': por_especie,
        'data_inicio': data_inicio,
        'data_fim':    data_fim,
        'total_geral': total_geral,
    })


@login_required
def relatorio_estoque(request):
    """Lotes atualmente em estoque, agrupados por espécie."""
    por_especie = (
        LoteProduto.objects.filter(status_estoque='N')
        .values('especie__nome_comum')
        .annotate(qtd_lotes=Count('id'), total_kg=Sum('peso_liquido'))
        .order_by('-total_kg')
    )
    total_kg = por_especie.aggregate(t=Sum('total_kg'))['t'] or 0

    return render(request, 'core/relatorio_estoque.html', {
        'por_especie': por_especie,
        'total_kg':    total_kg,
    })