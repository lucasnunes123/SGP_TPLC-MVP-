"""
Telas de câmara fria (entrada de caixas e estoque), pedidos e expedição.

As telas de leitura (câmara e expedição) funcionam de dois jeitos:
- com JavaScript (static/core/js/leitor.js): cada leitura é enviada em segundo
  plano e a resposta volta em JSON, sem recarregar a página;
- sem JavaScript: o formulário é enviado normalmente e a página recarrega com
  a mensagem de sucesso/erro.
"""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .forms import (
    ConcluirExpedicaoForm,
    ItemPedidoFormSet,
    LeituraCamaraForm,
    LeituraExpedicaoForm,
    PedidoForm,
)
from .models import Armazenamento, Caixa, LeituraExpedicao, Pedido, Produto
from .services import (
    FAIXAS_VALIDADE,
    OperacaoBloqueada,
    cancelar_pedido,
    concluir_expedicao,
    estoque_disponivel_por_produto,
    estornar_leitura_expedicao,
    registrar_entrada_camara,
    registrar_leitura_expedicao,
)


def _quer_json(request):
    return 'application/json' in request.headers.get('Accept', '')


def _responder_leitura(request, ok, mensagem, voltar, dados=None):
    if _quer_json(request):
        return JsonResponse({'ok': ok, 'mensagem': mensagem, **(dados or {})})
    (messages.success if ok else messages.error)(request, mensagem)
    return redirect(voltar)


def _dados_caixa(caixa):
    return {
        'numero': caixa.numero,
        'produto': caixa.produto.descricao,
        'lote': caixa.lote.codigo_lote,
        'peso': f'{caixa.peso_liquido:.3f}'.replace('.', ','),
        'validade': f'{caixa.data_validade:%d/%m/%Y}',
        'local': str(caixa.local or ''),
    }


# ── CÂMARA FRIA ─────────────────────────────────────────────────────────────

@login_required
@permission_required('core.change_caixa', raise_exception=True)
def leitura_camara(request):
    """Estação de leitura na porta da câmara: cada caixa lida entra no estoque."""
    voltar = reverse('core:leitura_camara')

    if request.method == 'POST':
        form = LeituraCamaraForm(request.POST)
        if not form.is_valid():
            erros = '; '.join(e for lista in form.errors.values() for e in lista)
            return _responder_leitura(request, False, f'Leitura inválida: {erros}', voltar)
        local, posicao = form.cleaned_data['local'], form.cleaned_data['posicao']
        # Lembra câmara e posição: o operador lê dezenas de caixas no mesmo lugar
        request.session['camara_local'] = local.pk
        request.session['camara_posicao'] = posicao
        try:
            caixa = registrar_entrada_camara(form.cleaned_data['codigo'], local, request.user, posicao)
        except OperacaoBloqueada as erro:
            return _responder_leitura(request, False, str(erro), voltar)
        return _responder_leitura(
            request, True, f'Caixa {caixa.numero} em estoque — {local}.', voltar,
            {'caixa': _dados_caixa(caixa)},
        )

    form = LeituraCamaraForm(initial={
        'local': request.session.get('camara_local'),
        'posicao': request.session.get('camara_posicao', ''),
    })
    hoje = timezone.localdate()
    entradas_hoje = Caixa.objects.filter(data_entrada_camara__date=hoje)
    return render(request, 'core/camara_leitura.html', {
        'form': form,
        'recentes': entradas_hoje.select_related('produto', 'lote', 'local').order_by('-data_entrada_camara')[:20],
        'total_hoje': entradas_hoje.count(),
    })


@login_required
def estoque_caixas(request):
    """Estoque caixa a caixa com filtros e totais."""
    hoje = timezone.localdate()
    status = request.GET.get('status', Caixa.STATUS_ESTOQUE)
    local_id = request.GET.get('local', '')
    produto_id = request.GET.get('produto', '')
    lote = request.GET.get('lote', '').strip()
    faixa = request.GET.get('faixa', '')

    caixas = Caixa.objects.select_related('produto__especie', 'lote', 'local')
    if status in dict(Caixa.STATUS):
        caixas = caixas.filter(status=status)
    if local_id.isdigit():
        caixas = caixas.filter(local_id=local_id)
    if produto_id.isdigit():
        caixas = caixas.filter(produto_id=produto_id)
    if lote:
        caixas = caixas.filter(lote__codigo_lote__icontains=lote)
    for chave, _rotulo, minimo, maximo, _cor in FAIXAS_VALIDADE:
        if faixa == chave:
            if minimo is not None:
                caixas = caixas.filter(data_validade__gte=hoje + timedelta(days=minimo))
            if maximo is not None:
                caixas = caixas.filter(data_validade__lte=hoje + timedelta(days=maximo))

    totais = caixas.aggregate(volumes=Count('id'), kg=Sum('peso_liquido'))
    por_produto = (
        caixas.values('produto__descricao').annotate(volumes=Count('id'), kg=Sum('peso_liquido')).order_by('-kg')
    )
    pagina = Paginator(caixas.order_by('data_validade', 'numero'), 100).get_page(request.GET.get('pagina'))
    filtros = request.GET.copy()
    filtros.pop('pagina', None)

    return render(request, 'core/estoque_caixas.html', {
        'pagina': pagina,
        'hoje': hoje,
        'totais': totais,
        'por_produto': por_produto,
        'opcoes_status': Caixa.STATUS,
        'locais': Armazenamento.objects.exclude(tipo='TU').order_by('nome_local'),
        'produtos': Produto.objects.order_by('descricao'),
        'faixas': [(f[0], f[1]) for f in FAIXAS_VALIDADE],
        'f': {'status': status, 'local': local_id, 'produto': produto_id, 'lote': lote, 'faixa': faixa},
        'querystring': filtros.urlencode(),
    })


# ── PEDIDOS ─────────────────────────────────────────────────────────────────

@login_required
def listar_pedidos(request):
    status = request.GET.get('status', '')
    busca = request.GET.get('q', '').strip()
    pedidos = Pedido.objects.select_related('cliente').annotate(
        pedida=Sum('itens__quantidade_caixas'),
    )
    if status in dict(Pedido.STATUS):
        pedidos = pedidos.filter(status=status)
    if busca:
        filtro = Q(cliente__nome__icontains=busca)
        if busca.isdigit():
            filtro |= Q(numero=int(busca))
        pedidos = pedidos.filter(filtro)
    return render(request, 'core/pedido_list.html', {
        'pedidos': pedidos[:200],
        'opcoes_status': Pedido.STATUS,
        'f_status': status,
        'busca': busca,
    })


def _salvar_pedido(request, pedido=None):
    dados = request.POST if request.method == 'POST' else None
    form = PedidoForm(dados, instance=pedido, initial=None if pedido else {'data_pedido': timezone.localdate()})
    formset = ItemPedidoFormSet(dados, instance=pedido or Pedido(), prefix='itens')
    if request.method == 'POST' and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            novo = form.save(commit=False)
            if not novo.pk:
                novo.created_by = request.user
            novo.save()
            formset.instance = novo
            itens = formset.save(commit=False)
            for item in itens:
                if not item.pk:
                    item.created_by = request.user
                item.save()
            for item in formset.deleted_objects:
                item.delete()
        messages.success(request, f'Pedido {novo.numero} salvo.')
        return redirect('core:detalhe_pedido', pk=novo.pk)
    return render(request, 'core/pedido_form.html', {'form': form, 'formset': formset, 'pedido': pedido})


@login_required
@permission_required('core.add_pedido', raise_exception=True)
def novo_pedido(request):
    return _salvar_pedido(request)


@login_required
@permission_required('core.change_pedido', raise_exception=True)
def editar_pedido(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    if pedido.status != Pedido.STATUS_ABERTO:
        messages.error(request, f'Pedido {pedido.numero} está "{pedido.get_status_display()}" e não pode mais ser editado.')
        return redirect('core:detalhe_pedido', pk=pk)
    return _salvar_pedido(request, pedido)


def _itens_com_progresso(pedido):
    itens = list(pedido.itens.select_related('produto').annotate(atendida=Count('leituras')))
    estoque = estoque_disponivel_por_produto([i.produto_id for i in itens])
    for item in itens:
        item.estoque_volumes, item.estoque_kg = estoque.get(item.produto_id, (0, 0))
        item.progresso = round(item.atendida * 100 / item.quantidade_caixas) if item.quantidade_caixas else 0
    return itens


@login_required
def detalhe_pedido(request, pk):
    """Espelho do pedido: cliente, itens, valores, entrega e andamento da carga."""
    pedido = get_object_or_404(Pedido.objects.select_related('cliente', 'remessa', 'created_by'), pk=pk)
    itens = _itens_com_progresso(pedido)
    return render(request, 'core/pedido_detalhe.html', {
        'pedido': pedido,
        'itens': itens,
        'total_pedida': sum(i.quantidade_caixas for i in itens),
        'total_atendida': sum(i.atendida for i in itens),
        'valor_estimado': sum((i.valor_estimado for i in itens), 0),
        'valor_real': sum((i.valor_real for i in itens), 0),
        'pode_expedir': pedido.status in (Pedido.STATUS_ABERTO, Pedido.STATUS_SEPARACAO),
    })


@login_required
@permission_required('core.change_pedido', raise_exception=True)
@require_POST
def cancelar_pedido_view(request, pk):
    pedido = get_object_or_404(Pedido, pk=pk)
    try:
        cancelar_pedido(pedido)
    except OperacaoBloqueada as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, f'Pedido {pedido.numero} cancelado.')
    return redirect('core:detalhe_pedido', pk=pk)


# ── EXPEDIÇÃO ───────────────────────────────────────────────────────────────

def _progresso_json(pedido):
    itens = _itens_com_progresso(pedido)
    pedida = sum(i.quantidade_caixas for i in itens)
    atendida = sum(i.atendida for i in itens)
    return {
        'pedida': pedida,
        'atendida': atendida,
        'percentual': round(atendida * 100 / pedida) if pedida else 0,
        'itens': [{'id': i.pk, 'atendida': i.atendida, 'pedida': i.quantidade_caixas, 'progresso': i.progresso}
                  for i in itens],
    }


@login_required
@permission_required('core.add_leituraexpedicao', raise_exception=True)
def expedicao_pedido(request, pk):
    """Carga do caminhão: cada caixa lida é conferida contra o pedido."""
    pedido = get_object_or_404(Pedido.objects.select_related('cliente'), pk=pk)
    voltar = reverse('core:expedicao_pedido', args=[pk])

    if request.method == 'POST':
        form = LeituraExpedicaoForm(request.POST)
        if not form.is_valid():
            return _responder_leitura(request, False, 'Leitura vazia.', voltar)
        try:
            leitura = registrar_leitura_expedicao(pedido, form.cleaned_data['codigo'], request.user)
        except OperacaoBloqueada as erro:
            return _responder_leitura(request, False, str(erro), voltar, {'progresso': _progresso_json(pedido)})
        caixa = leitura.caixa
        return _responder_leitura(
            request, True, f'Caixa {caixa.numero} embarcada — {caixa.produto.descricao}.', voltar,
            {'caixa': _dados_caixa(caixa), 'progresso': _progresso_json(pedido),
             'estornar_url': reverse('core:estornar_leitura', args=[leitura.pk])},
        )

    if pedido.status not in (Pedido.STATUS_ABERTO, Pedido.STATUS_SEPARACAO):
        messages.error(request, f'Pedido {pedido.numero} está "{pedido.get_status_display()}" e não aceita leituras.')
        return redirect('core:detalhe_pedido', pk=pk)

    return render(request, 'core/expedicao_leitura.html', {
        'pedido': pedido,
        'form': LeituraExpedicaoForm(),
        'itens': _itens_com_progresso(pedido),
        'progresso': _progresso_json(pedido),
        'leituras': LeituraExpedicao.objects.filter(item__pedido=pedido)
                    .select_related('caixa__produto', 'caixa__lote').order_by('-created_at')[:50],
        'pode_estornar': request.user.has_perm('core.delete_leituraexpedicao'),
    })


@login_required
@permission_required('core.delete_leituraexpedicao', raise_exception=True)
@require_POST
def estornar_leitura_view(request, pk):
    leitura = get_object_or_404(LeituraExpedicao.objects.select_related('item__pedido', 'caixa'), pk=pk)
    pedido = leitura.item.pedido
    numero = leitura.caixa.numero
    try:
        estornar_leitura_expedicao(leitura)
    except OperacaoBloqueada as erro:
        messages.error(request, str(erro))
    else:
        messages.success(request, f'Leitura da caixa {numero} estornada; caixa de volta ao estoque.')
    return redirect('core:expedicao_pedido', pk=pedido.pk)


@login_required
@permission_required('core.add_remessa', raise_exception=True)
def concluir_expedicao_view(request, pk):
    pedido = get_object_or_404(Pedido.objects.select_related('cliente'), pk=pk)
    progresso = _progresso_json(pedido)

    if request.method == 'POST':
        form = ConcluirExpedicaoForm(request.POST)
        if form.is_valid():
            try:
                remessa = concluir_expedicao(pedido, request.user, **form.cleaned_data)
            except OperacaoBloqueada as erro:
                form.add_error(None, str(erro))
            else:
                messages.success(request, f'Pedido {pedido.numero} expedido. Remessa {remessa.pk} criada.')
                return redirect('core:detalhe_pedido', pk=pk)
    else:
        form = ConcluirExpedicaoForm()

    return render(request, 'core/expedicao_concluir.html', {
        'pedido': pedido,
        'form': form,
        'progresso': progresso,
        'parcial': progresso['atendida'] < progresso['pedida'],
        'faltam': max(progresso['pedida'] - progresso['atendida'], 0),
    })
