from django.urls import path

from . import views, views_expedicao, views_industria

# app_name cria um "namespace" — permite chamar URLs como 'core:registrar_desembarque'
# em vez de só 'registrar_desembarque', evitando conflitos entre apps
app_name = 'core'

urlpatterns = [
    path('',                       views.dashboard,           name='dashboard'),
    path('desembarque/',           views.listar_desembarques, name='listar_desembarques'),
    path('desembarque/novo/', views.registrar_desembarque, name='registrar_desembarque'),

    path('atracacoes/',                    views.listar_atracacoes,   name='listar_atracacoes'),
    path('atracacoes/nova/',               views.registrar_atracacao, name='registrar_atracacao'),
    path('atracacoes/<int:pk>/',           views.detalhe_atracacao,   name='detalhe_atracacao'),
    path('atracacoes/<int:pk>/desatracar/', views.desatracar,         name='desatracar'),

    path('lotes/',                          views.listar_lotes,           name='listar_lotes'),
    path('lotes/<int:pk>/',                 views.detalhe_lote,           name='detalhe_lote'),
    path('lotes/<int:pk>/movimentacao/',   views.registrar_movimentacao,  name='registrar_movimentacao'),
    path('lotes/<int:pk>/processamento/', views.registrar_processamento, name='registrar_processamento'),

    path('remessas/',          views.listar_remessas,  name='listar_remessas'),
    path('remessas/nova/',     views.registrar_remessa, name='registrar_remessa'),
    path('remessas/<int:pk>/', views.detalhe_remessa,   name='detalhe_remessa'),

    path('relatorios/volumes/', views.relatorio_volumes, name='relatorio_volumes'),
    path('relatorios/estoque/', views.relatorio_estoque, name='relatorio_estoque'),
    path('relatorios/rendimento/', views_industria.relatorio_rendimento, name='relatorio_rendimento'),

    # ── Fluxo industrial ──
    path('pesagem/', views_industria.pesagem_inicio, name='pesagem_inicio'),
    path('lotes/<int:pk>/pesagem/<str:tipo>/', views_industria.registrar_pesagem_view, name='registrar_pesagem'),
    path('pesagens/<int:pk>/excluir/', views_industria.excluir_pesagem_view, name='excluir_pesagem'),
    path('tunel/',                     views_industria.painel_tunel,       name='painel_tunel'),
    path('tunel/fechar/',              views_industria.fechar_tunel_view,  name='fechar_tunel'),
    path('embalagem/',                 views_industria.embalagem_inicio,   name='embalagem_inicio'),
    path('lotes/<int:pk>/embalagem/',  views_industria.embalar_lote,       name='embalar_lote'),
    path('caixas/etiquetas/',          views_industria.imprimir_etiquetas, name='imprimir_etiquetas'),

    path('camara/',                            views_expedicao.leitura_camara,          name='leitura_camara'),
    path('estoque/caixas/',                    views_expedicao.estoque_caixas,          name='estoque_caixas'),
    path('pedidos/',                           views_expedicao.listar_pedidos,          name='listar_pedidos'),
    path('pedidos/novo/',                      views_expedicao.novo_pedido,             name='novo_pedido'),
    path('pedidos/<int:pk>/',                  views_expedicao.detalhe_pedido,          name='detalhe_pedido'),
    path('pedidos/<int:pk>/editar/',           views_expedicao.editar_pedido,           name='editar_pedido'),
    path('pedidos/<int:pk>/cancelar/',         views_expedicao.cancelar_pedido_view,    name='cancelar_pedido'),
    path('pedidos/<int:pk>/expedicao/',        views_expedicao.expedicao_pedido,        name='expedicao_pedido'),
    path('pedidos/<int:pk>/expedicao/concluir/', views_expedicao.concluir_expedicao_view, name='concluir_expedicao'),
    path('expedicao/leituras/<int:pk>/estornar/', views_expedicao.estornar_leitura_view, name='estornar_leitura'),
]