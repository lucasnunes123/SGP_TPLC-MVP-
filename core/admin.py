from django.contrib import admin

from .models import (
    Fornecedor,
    Armazenamento,
    Caixa,
    Classificacao,
    Cliente,
    FechamentoTunel,
    ItemPedido,
    LeituraExpedicao,
    Pedido,
    Pesagem,
    Produto,
    Recipiente,
    Sequencia,
    Atracacao,
    Desembarque,
    Documento,
    Embarcacao,
    Especie,
    EstabelecimentoSIF,
    LoteProduto,
    MovimentacaoEstoque,
    Processamento,
    Remessa,
    Tarifa,
    Tripulante,
)


@admin.register(Fornecedor)
class FornecedorAdmin(admin.ModelAdmin):
    list_display = ('nome', 'nome_fantasia', 'tipo_pessoa', 'cpf_cnpj', 'cidade', 'uf', 'telefone', 'ativo')
    list_filter = ('tipo_pessoa', 'uf', 'ativo')
    search_fields = ('nome', 'nome_fantasia', 'cpf_cnpj', 'rgp')


@admin.register(Embarcacao)
class EmbarcacaoAdmin(admin.ModelAdmin):
    list_display = ('nome', 'rgp', 'categoria', 'modelo', 'nome_mestre', 'fornecedor')
    autocomplete_fields = ('fornecedor',)
    search_fields = ('nome', 'rgp', 'tie')
    list_filter = ('categoria', 'modelo')


class TripulanteInline(admin.TabularInline):
    model = Tripulante
    extra = 1


@admin.register(Atracacao)
class AtracacaoAdmin(admin.ModelAdmin):
    list_display = ('embarcacao', 'local_cais', 'data_hora_atracacao', 'data_hora_desatracacao', 'esta_atracada')
    list_filter = ('local_cais',)
    search_fields = ('embarcacao__nome', 'embarcacao__rgp', 'responsavel_atracacao')
    date_hierarchy = 'data_hora_atracacao'
    inlines = [TripulanteInline]

    @admin.display(boolean=True, description='Atracada?')
    def esta_atracada(self, obj):
        return obj.esta_atracada


@admin.register(Tarifa)
class TarifaAdmin(admin.ModelAdmin):
    list_display = ('servico', 'categoria', 'unidade_cobranca', 'valor', 'vigente_desde', 'ativo')
    list_filter = ('categoria', 'ativo')
    search_fields = ('servico',)


@admin.register(Especie)
class EspecieAdmin(admin.ModelAdmin):
    list_display = ('nome_comum', 'nome_cientifico')
    search_fields = ('nome_comum', 'nome_cientifico')


@admin.register(Desembarque)
class DesembarqueAdmin(admin.ModelAdmin):
    list_display = ('origem_display', 'tipo_origem', 'especie', 'quantidade', 'data_hora', 'local', 'numero_nota_fiscal', 'numero_lacre')
    list_filter = ('tipo_origem', 'especie', 'embarcacao', 'fornecedor', 'data_hora', 'salao')
    search_fields = ('numero_nota_fiscal', 'local', 'numero_lacre', 'veiculo_placa')
    date_hierarchy = 'data_hora'


@admin.register(LoteProduto)
class LoteProdutoAdmin(admin.ModelAdmin):
    list_display = ('codigo_lote', 'especie', 'peso_liquido', 'qualidade', 'status_estoque', 'desembarque')
    list_filter = ('qualidade', 'status_estoque', 'especie')
    search_fields = ('codigo_lote',)


@admin.register(Processamento)
class ProcessamentoAdmin(admin.ModelAdmin):
    list_display = ('lote_origem', 'lote_resultado', 'tipo_processamento', 'data_hora')
    list_filter = ('tipo_processamento', 'data_hora')
    search_fields = ('lote_origem__codigo_lote', 'lote_resultado__codigo_lote')
    date_hierarchy = 'data_hora'


@admin.register(EstabelecimentoSIF)
class EstabelecimentoSIFAdmin(admin.ModelAdmin):
    list_display = ('nome', 'codigo_sif', 'cnpj')
    search_fields = ('nome', 'codigo_sif', 'cnpj')


@admin.register(Armazenamento)
class ArmazenamentoAdmin(admin.ModelAdmin):
    list_display = ('nome_local', 'tipo', 'capacidade_kg')
    list_filter = ('tipo',)
    search_fields = ('nome_local',)


@admin.register(MovimentacaoEstoque)
class MovimentacaoEstoqueAdmin(admin.ModelAdmin):
    list_display = ('lote', 'local', 'tipo_movimentacao', 'data_hora', 'temperatura_c')
    list_filter = ('tipo_movimentacao', 'local')
    search_fields = ('lote__codigo_lote',)
    date_hierarchy = 'data_hora'


@admin.register(Remessa)
class RemessaAdmin(admin.ModelAdmin):
    list_display = ('id', 'destinatario_sif', 'nome_comprador', 'data_hora_saida', 'nota_fiscal_saida', 'placa_veiculo')
    list_filter = ('destinatario_sif', 'tipo_veiculo')
    search_fields = ('nota_fiscal_saida', 'nome_comprador', 'placa_veiculo', 'numero_lacre')
    filter_horizontal = ('lotes',)
    date_hierarchy = 'data_hora_saida'


@admin.register(Documento)
class DocumentoAdmin(admin.ModelAdmin):
    list_display = ('tipo_documento', 'numeracao', 'data_emissao', 'remessa', 'lote')
    list_filter = ('tipo_documento',)
    search_fields = ('numeracao',)
    date_hierarchy = 'data_emissao'


# ── INDÚSTRIA ───────────────────────────────────────────────────────────────

@admin.register(Classificacao)
class ClassificacaoAdmin(admin.ModelAdmin):
    list_display = ('grupo', 'descricao', 'ativo')
    list_filter = ('grupo', 'ativo')


@admin.register(Recipiente)
class RecipienteAdmin(admin.ModelAdmin):
    list_display = ('nome', 'tara_kg', 'ativo')


@admin.register(Pesagem)
class PesagemAdmin(admin.ModelAdmin):
    list_display = ('lote', 'tipo', 'data_hora', 'especie', 'classificacao', 'peso_bruto', 'tara_total', 'peso_liquido', 'tunel')
    list_filter = ('tipo', 'especie', 'tunel')
    search_fields = ('lote__codigo_lote',)
    readonly_fields = ('tara_total', 'peso_liquido')
    date_hierarchy = 'data_hora'


@admin.register(FechamentoTunel)
class FechamentoTunelAdmin(admin.ModelAdmin):
    list_display = ('lote', 'tunel', 'data_hora', 'temperatura_final_c')
    list_filter = ('tunel',)


@admin.register(Produto)
class ProdutoAdmin(admin.ModelAdmin):
    list_display = ('codigo', 'descricao', 'especie', 'classificacao', 'embalagem', 'peso_nominal_kg', 'validade_dias', 'ativo')
    list_filter = ('especie', 'ativo')
    search_fields = ('codigo', 'descricao')


@admin.register(Caixa)
class CaixaAdmin(admin.ModelAdmin):
    list_display = ('numero', 'produto', 'lote', 'peso_liquido', 'data_fabricacao', 'data_validade', 'local', 'status')
    list_filter = ('status', 'local', 'produto__especie')
    search_fields = ('numero', 'lote__codigo_lote')
    readonly_fields = ('numero',)
    date_hierarchy = 'data_validade'


@admin.register(Cliente)
class ClienteAdmin(admin.ModelAdmin):
    list_display = ('nome', 'cpf_cnpj', 'cidade', 'uf', 'telefone', 'ativo')
    search_fields = ('nome', 'cpf_cnpj')
    list_filter = ('uf', 'ativo')


class ItemPedidoInline(admin.TabularInline):
    model = ItemPedido
    extra = 1


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    list_display = ('numero', 'cliente', 'data_pedido', 'status', 'progresso_percentual')
    list_filter = ('status',)
    search_fields = ('numero', 'cliente__nome')
    readonly_fields = ('numero',)
    inlines = [ItemPedidoInline]


@admin.register(LeituraExpedicao)
class LeituraExpedicaoAdmin(admin.ModelAdmin):
    list_display = ('caixa', 'item', 'created_at', 'created_by')
    search_fields = ('caixa__numero', 'item__pedido__numero')


@admin.register(Sequencia)
class SequenciaAdmin(admin.ModelAdmin):
    list_display = ('nome', 'ultimo_valor')
    readonly_fields = ('nome', 'ultimo_valor')
