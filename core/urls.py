from django.urls import path

from . import views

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
]