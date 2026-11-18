from decimal import Decimal

from django import forms
from django.forms import formset_factory

from .models import (
    Armazenamento,
    Atracacao,
    Classificacao,
    Cliente,
    Desembarque,
    Documento,
    Fornecedor,
    ItemPedido,
    LoteProduto,
    MovimentacaoEstoque,
    Pedido,
    Pesagem,
    Processamento,
    Produto,
    Recipiente,
    Remessa,
    Tripulante,
)


class AtracacaoForm(forms.ModelForm):
    class Meta:
        model = Atracacao
        fields = ['embarcacao', 'local_cais', 'data_hora_atracacao', 'responsavel_atracacao', 'telefone_responsavel', 'observacoes']
        widgets = {
            'data_hora_atracacao': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
        }
        help_texts = {
            'local_cais': 'Cais, doca ou ponte de acostagem utilizada.',
            'responsavel_atracacao': 'Fiscal responsável pela atracação (assina o formulário em papel).',
        }


class TripulanteForm(forms.ModelForm):
    class Meta:
        model = Tripulante
        fields = ['nome_completo', 'cpf_cnpj']


# extra=1 → começa com 1 linha em branco; min_num=1 → exige ao menos 1 tripulante
TripulanteFormSet = formset_factory(TripulanteForm, extra=1, min_num=1, validate_min=True)


class DesatracacaoForm(forms.ModelForm):
    class Meta:
        model = Atracacao
        fields = ['data_hora_desatracacao']
        widgets = {
            'data_hora_desatracacao': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
        }


class DesembarqueForm(forms.ModelForm):
    class Meta:
        model = Desembarque
        fields = [
            'tipo_origem', 'embarcacao', 'fornecedor', 'motorista_nome', 'especie', 'quantidade', 'data_hora', 'local', 'numero_nota_fiscal',
            'atracacao', 'hora_termino', 'salao', 'limpeza_inicial', 'limpeza_final',
            'hidrometro_inicial', 'hidrometro_final', 'veiculo_placa', 'numero_lacre',
            'peso_caixa_kg', 'quantidade_caixas',
        ]
        widgets = {
            'data_hora': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
            'hora_termino': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
        }
        help_texts = {
            'embarcacao': 'Chegada por embarcação: selecione o barco pelo RGP cadastrado.',
            'fornecedor': 'Chegada por caminhão: obrigatório. Por embarcação: opcional (usa o dono do barco).',
            'especie':    'Espécie principal do lote. Desembarques mistos registre um por espécie.',
            'quantidade': 'Peso bruto total desembarcado, em kg.',
            'local':      'Local físico do desembarque (ex: Cais 1, Trapiche Norte).',
            # numero_nota_fiscal já tem help_text definido no model — será herdado automaticamente
            'atracacao': 'Atracação vinculada a esta descarga, se já registrada.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['atracacao'].required = False
        self.fields['atracacao'].queryset = Atracacao.objects.order_by('-data_hora_atracacao')
        self.fields['fornecedor'].queryset = Fornecedor.objects.filter(ativo=True)
        # Envio sem 'tipo_origem' (formulário antigo/integração) = chegada por embarcação, como antes
        self.fields['tipo_origem'].required = False

    def clean_tipo_origem(self):
        return self.cleaned_data.get('tipo_origem') or Desembarque.ORIGEM_EMBARCACAO


class LoteInicialForm(forms.ModelForm):
    class Meta:
        model = LoteProduto
        fields = ['especie', 'peso_liquido', 'qualidade']
        help_texts = {
            'especie':      'Confirme a espécie do lote (pode diferir do desembarque em misturas).',
            'peso_liquido': 'Peso líquido após desconto de gelo e embalagem, em kg.',
            'qualidade':    'Fresco = sem congelamento. Congelado = já congelado na embarcação.',
        }


class ProcessamentoForm(forms.ModelForm):
    class Meta:
        model = Processamento
        fields = ['tipo_processamento', 'data_hora']
        widgets = {
            'data_hora': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
        }


class LoteGeradoForm(forms.ModelForm):
    """
    Formulário para um único lote gerado pelo processamento.
    Usado dentro do LoteGeradoFormSet — cada linha da tabela é uma instância.
    """
    class Meta:
        model = LoteProduto
        fields = ['especie', 'peso_liquido', 'qualidade']


# formset_factory transforma LoteGeradoForm em um "conjunto de formulários".
# extra=1   → começa com 1 linha em branco
# min_num=1 → exige pelo menos 1 lote gerado
# validate_min=True → valida o min_num no POST
LoteGeradoFormSet = formset_factory(LoteGeradoForm, extra=1, min_num=1, validate_min=True)


class RemessaForm(forms.ModelForm):
    """
    ManyToManyField vira um ModelMultipleChoiceField automaticamente.
    Filtramos só lotes 'No Estoque' — não faz sentido expedir o que já saiu.
    CheckboxSelectMultiple troca o <select múltiplo> por checkboxes visuais.
    """
    lotes = forms.ModelMultipleChoiceField(
        queryset=LoteProduto.objects.filter(status_estoque='N').select_related('especie'),
        widget=forms.CheckboxSelectMultiple,
        label='Lotes a expedir',
        help_text='Selecione todos os lotes que saem nesta remessa.',
    )

    class Meta:
        model = Remessa
        fields = [
            'lotes', 'data_hora_saida', 'destinatario_sif', 'nome_comprador',
            'nota_fiscal_saida', 'dados_transporte', 'tipo_veiculo', 'placa_veiculo', 'numero_lacre',
        ]
        widgets = {
            'data_hora_saida': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
        }
        help_texts = {
            'nota_fiscal_saida': 'Número da NF-e de saída emitida pelo terminal.',
            'dados_transporte':  'Transportadora, placa do veículo e nome do motorista.',
            'destinatario_sif':  'Deixe em branco para venda avulsa no salão (preencha Nome do Comprador).',
        }

    def clean(self):
        cleaned = super().clean()
        destinatario = cleaned.get('destinatario_sif')
        nome_comprador = (cleaned.get('nome_comprador') or '').strip()
        if not destinatario and not nome_comprador:
            raise forms.ValidationError(
                'Informe o destinatário SIF ou o Nome do Comprador (venda avulsa).'
            )
        return cleaned


class DocumentoForm(forms.ModelForm):
    """
    Documento é opcional na criação de uma remessa.
    clean() garante que o documento tenha ao menos um vínculo (remessa ou lote).
    Como aqui o documento é sempre criado junto à remessa, o vínculo é garantido
    pela view — o clean() funciona como segunda linha de defesa.
    """
    class Meta:
        model = Documento
        fields = ['tipo_documento', 'numeracao', 'data_emissao']
        widgets = {
            'data_emissao': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
        }

    def clean(self):
        """
        clean() é chamado por is_valid() após validar cada campo individualmente.
        Aqui fazemos validação cruzada: exigimos ao menos numeracao preenchida
        (se o form foi enviado, o operador quis criar um documento).
        A associação à remessa é feita pela view após salvar.
        """
        cleaned = super().clean()
        numeracao = cleaned.get('numeracao', '').strip()
        tipo = cleaned.get('tipo_documento')
        if tipo and not numeracao:
            raise forms.ValidationError(
                'Informe a numeração do documento %(tipo)s.',
                params={'tipo': tipo},
            )
        return cleaned


class MovimentacaoEstoqueForm(forms.ModelForm):
    class Meta:
        model = MovimentacaoEstoque
        fields = ['tipo_movimentacao', 'local', 'temperatura_c', 'data_hora']
        widgets = {
            'data_hora': forms.DateTimeInput(
                attrs={'type': 'datetime-local'},
                format='%Y-%m-%dT%H:%M',
            ),
        }
        help_texts = {
            'local':        'Local de destino (câmara, corredor) onde o lote será armazenado.',
            'temperatura_c': 'Temperatura registrada no momento da movimentação (opcional).',
            'tipo_movimentacao': (
                'Entrada = chegou ao estoque. '
                'Transferência = mudou de local. '
                'Saída = saiu do terminal.'
            ),
        }

class PesagemForm(forms.ModelForm):
    """
    Formulário de balança. `lote` e `tipo` vêm da URL e já estão na instância
    (instance=Pesagem(lote=..., tipo=...)), por isso não aparecem como campos.
    data_hora é o momento do registro: o operador não digita hora.
    """
    class Meta:
        model = Pesagem
        fields = [
            'especie', 'classificacao', 'linha', 'recipiente', 'quantidade_recipientes',
            'peso_bruto', 'temperatura_c', 'tunel', 'foto',
        ]
        widgets = {
            # inputmode="decimal" abre o teclado numérico no tablet
            'peso_bruto': forms.NumberInput(attrs={'step': '0.001', 'inputmode': 'decimal', 'autofocus': True}),
            'temperatura_c': forms.NumberInput(attrs={'step': '0.1', 'inputmode': 'decimal'}),
            'quantidade_recipientes': forms.NumberInput(attrs={'min': '1', 'inputmode': 'numeric'}),
            # capture="environment" abre direto a câmera traseira no tablet/celular
            'foto': forms.ClearableFileInput(attrs={'accept': 'image/*', 'capture': 'environment'}),
        }
        help_texts = {
            'peso_bruto': 'Peso mostrado na balança, com os recipientes.',
            'quantidade_recipientes': 'Quantos recipientes estão na balança (a tara é multiplicada por este número).',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['classificacao'].queryset = Classificacao.objects.filter(ativo=True)
        self.fields['recipiente'].queryset = Recipiente.objects.filter(ativo=True)

        if self.instance.tipo == Pesagem.TIPO_POS:
            # No salão o peixe já foi classificado e segue para um túnel
            self.fields['classificacao'].required = True
            self.fields['tunel'].queryset = Armazenamento.objects.filter(tipo='TU')
        else:
            # Entrada na linha: ainda não há classificação final nem túnel
            del self.fields['tunel']

        if not self.is_bound and self.instance.lote_id and not self.initial.get('especie'):
            self.initial['especie'] = self.instance.lote.especie_id


class FecharTunelForm(forms.Form):
    lote = forms.ModelChoiceField(queryset=LoteProduto.objects.all(), widget=forms.HiddenInput)
    tunel = forms.ModelChoiceField(queryset=Armazenamento.objects.filter(tipo='TU'), widget=forms.HiddenInput)
    temperatura_final_c = forms.DecimalField(
        label='Temperatura final (°C)', max_digits=5, decimal_places=2, required=False,
        widget=forms.NumberInput(attrs={'step': '0.1', 'inputmode': 'decimal', 'placeholder': 'Ex.: -18'}),
    )


class EmbalagemForm(forms.Form):
    produto = forms.ModelChoiceField(queryset=Produto.objects.none())
    quantidade = forms.IntegerField(
        label='Quantidade de caixas', min_value=1, max_value=500,
        widget=forms.NumberInput(attrs={'inputmode': 'numeric'}),
    )
    peso_liquido = forms.DecimalField(
        label='Peso líquido por caixa (kg)', max_digits=8, decimal_places=3, min_value=Decimal('0.001'),
        widget=forms.NumberInput(attrs={'step': '0.001', 'inputmode': 'decimal'}),
        help_text='Vem do peso nominal do produto; ajuste se a caixa tiver outro peso.',
    )
    data_fabricacao = forms.DateField(
        label='Data de fabricação', widget=forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
        help_text='A validade é calculada pelo prazo do produto.',
    )

    def __init__(self, *args, lote, **kwargs):
        super().__init__(*args, **kwargs)
        # Só produtos da mesma espécie do lote
        self.fields['produto'].queryset = Produto.objects.filter(ativo=True, especie=lote.especie_id)


# ── CÂMARA, PEDIDO E EXPEDIÇÃO ──────────────────────────────────────────────

class LeituraCamaraForm(forms.Form):
    local = forms.ModelChoiceField(
        label='Câmara', queryset=Armazenamento.objects.exclude(tipo='TU').order_by('nome_local'),
    )
    posicao = forms.CharField(label='Posição (opcional)', max_length=20, required=False,
                              widget=forms.TextInput(attrs={'placeholder': 'Rua/palete'}))
    codigo = forms.CharField(label='Leitura', max_length=200,
                             widget=forms.TextInput(attrs={'autocomplete': 'off', 'autofocus': True}))


class LeituraExpedicaoForm(forms.Form):
    codigo = forms.CharField(label='Leitura', max_length=200,
                             widget=forms.TextInput(attrs={'autocomplete': 'off', 'autofocus': True}))


DATA_WIDGET = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


class PedidoForm(forms.ModelForm):
    class Meta:
        model = Pedido
        fields = ['cliente', 'data_pedido', 'condicao_pagamento', 'data_entrega', 'endereco_entrega', 'observacoes']
        widgets = {
            'data_pedido': DATA_WIDGET,
            'data_entrega': DATA_WIDGET,
            'observacoes': forms.Textarea(attrs={'rows': 3}),
        }
        help_texts = {'endereco_entrega': 'Em branco = endereço do cadastro do cliente.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cliente'].queryset = Cliente.objects.filter(ativo=True)

    def clean(self):
        cleaned = super().clean()
        cliente = cleaned.get('cliente')
        if cliente and not cleaned.get('endereco_entrega'):
            partes = [cliente.endereco, cliente.cidade, cliente.uf]
            cleaned['endereco_entrega'] = ' - '.join(p for p in partes if p)
        pedido, entrega = cleaned.get('data_pedido'), cleaned.get('data_entrega')
        if pedido and entrega and entrega < pedido:
            self.add_error('data_entrega', 'A entrega não pode ser antes da data do pedido.')
        return cleaned


class ItemPedidoForm(forms.ModelForm):
    class Meta:
        model = ItemPedido
        fields = ['produto', 'quantidade_caixas', 'preco_kg']
        widgets = {
            'quantidade_caixas': forms.NumberInput(attrs={'min': '1', 'inputmode': 'numeric'}),
            'preco_kg': forms.NumberInput(attrs={'step': '0.01', 'inputmode': 'decimal'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['produto'].queryset = Produto.objects.filter(ativo=True)
        self.fields['quantidade_caixas'].min_value = 1


class BaseItemPedidoFormSet(forms.BaseInlineFormSet):
    def clean(self):
        # Checa antes do super(): a validação de unicidade do Django também
        # pegaria, mas com uma mensagem genérica ("corrija o valor duplicado").
        vistos = set()
        for form in self.forms:
            dados = getattr(form, 'cleaned_data', None)
            if not dados or dados.get('DELETE'):
                continue
            produto = dados.get('produto')
            if produto in vistos:
                raise forms.ValidationError(
                    f'Produto repetido no pedido ({produto.descricao}); some as quantidades numa linha só.'
                )
            vistos.add(produto)
        super().clean()


ItemPedidoFormSet = forms.inlineformset_factory(
    Pedido, ItemPedido, form=ItemPedidoForm, formset=BaseItemPedidoFormSet,
    extra=3, min_num=1, validate_min=True, can_delete=True,
)


class ConcluirExpedicaoForm(forms.Form):
    nota_fiscal_saida = forms.CharField(label='NF-e de saída', max_length=20)
    dados_transporte = forms.CharField(label='Transportadora / motorista', max_length=100)
    tipo_veiculo = forms.ChoiceField(label='Tipo de veículo', required=False,
                                     choices=[('', '---------')] + Remessa._meta.get_field('tipo_veiculo').choices)
    placa_veiculo = forms.CharField(label='Placa', max_length=10, required=False)
    numero_lacre = forms.CharField(label='Nº do lacre', max_length=30, required=False)
