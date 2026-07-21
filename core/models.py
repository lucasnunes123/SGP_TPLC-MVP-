from django.conf import settings
from django.db import models


class TimeStampedModel(models.Model):
    """
    Model abstrato que adiciona campos de auditoria em todos os models filhos.
    'abstract = True' faz o Django NAO criar tabela para esta classe:
    ela so serve como molde que os outros models herdam.
    """
    created_at = models.DateTimeField(auto_now_add=True)  # preenchido 1x na criacao
    updated_at = models.DateTimeField(auto_now=True)      # atualizado a cada save()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,  # referencia indireta ao model User (boa pratica)
        null=True, blank=True,     # null porque nem sempre ha usuario logado (ex: migrations)
        on_delete=models.SET_NULL, # se o usuario for deletado, mantem o registro
        related_name='+',          # '+' = nao cria relacao inversa em User (evita poluicao)
    )

    class Meta:
        abstract = True            # <-- a linha que impede a criacao de tabela


class Embarcacao(TimeStampedModel):
    rgp = models.CharField(max_length=20, unique=True)
    nome = models.CharField(max_length=50)
    categoria = models.CharField(max_length=50)
    tie = models.CharField('TIE', max_length=30, blank=True, help_text='Título de Inscrição de Embarcação.')
    modelo = models.CharField(
        max_length=15,
        blank=True,
        choices=[
            ('CAMARONEIRO', 'Camaroneiro'),
            ('PARELHA', 'Parelha'),
            ('TRAINEIRA', 'Traineira'),
            ('EMALHE', 'Emalhe'),
            ('ARRASTO', 'Arrasto'),
        ],
    )
    nome_mestre = models.CharField(max_length=100, blank=True)
    telefone_mestre = models.CharField(max_length=20, blank=True)
    numero_cadastro_empresa = models.CharField(max_length=30, blank=True)
    empresa_faturamento = models.CharField(max_length=100, blank=True)
    cnpj_faturamento = models.CharField('CNPJ', max_length=20, blank=True)
    telefone_empresa = models.CharField(max_length=20, blank=True)
    comprimento_m = models.DecimalField(
        'Comprimento (m)', max_digits=6, decimal_places=2, null=True, blank=True,
        help_text='Usado para cobrança de acostagem por metro linear.',
    )

    def __str__(self):
        return self.nome


class Atracacao(TimeStampedModel):
    embarcacao = models.ForeignKey(Embarcacao, on_delete=models.CASCADE, related_name='atracacoes')
    local_cais = models.CharField(max_length=50)
    data_hora_atracacao = models.DateTimeField()
    data_hora_desatracacao = models.DateTimeField(null=True, blank=True)
    responsavel_atracacao = models.CharField(
        max_length=100,
        help_text='Nome do fiscal responsável pela atracação (assinatura do formulário em papel).',
    )
    telefone_responsavel = models.CharField(max_length=20, blank=True)
    observacoes = models.TextField(blank=True)

    @property
    def esta_atracada(self):
        return self.data_hora_desatracacao is None

    def __str__(self):
        return f"{self.embarcacao.nome} - {self.local_cais} - {self.data_hora_atracacao:%d/%m/%Y %H:%M}"


class Tripulante(TimeStampedModel):
    atracacao = models.ForeignKey(Atracacao, on_delete=models.CASCADE, related_name='tripulantes')
    nome_completo = models.CharField(max_length=100)
    cpf_cnpj = models.CharField('CPF/CNPJ', max_length=20)

    def __str__(self):
        return self.nome_completo


class Especie(TimeStampedModel):
    nome_comum = models.CharField(max_length=50, unique=True)
    nome_cientifico = models.CharField(max_length=50)

    def __str__(self):
        return self.nome_comum


class Desembarque(TimeStampedModel):
    embarcacao = models.ForeignKey(Embarcacao, on_delete=models.CASCADE)
    especie = models.ForeignKey(Especie, on_delete=models.CASCADE)
    quantidade = models.IntegerField()
    data_hora = models.DateTimeField(help_text='Hora de início da operação de descarga.')
    local = models.CharField(max_length=50)
    numero_nota_fiscal = models.CharField(
        max_length=20,
        blank=True,
        help_text='Número da Nota Fiscal do Pescado emitida pelo pescador/cooperativa. '
                  'Deixe em branco se ainda não disponível (pescador artesanal sem NF).',
    )
    atracacao = models.ForeignKey(
        Atracacao, on_delete=models.SET_NULL, null=True, blank=True, related_name='desembarques',
        help_text='Atracação vinculada a esta descarga, quando registrada.',
    )
    hora_termino = models.DateTimeField(null=True, blank=True, help_text='Hora de término da operação de descarga.')
    salao = models.CharField(
        max_length=10, blank=True,
        choices=[('S2', 'Salão 2'), ('S3', 'Salão 3'), ('S4', 'Salão 4'), ('CAIS', 'Cais')],
    )
    limpeza_inicial = models.CharField(
        max_length=10, blank=True,
        choices=[('BOA', 'Boa'), ('REG', 'Regular'), ('RUIM', 'Ruim')],
    )
    limpeza_final = models.CharField(
        max_length=10, blank=True,
        choices=[('BOA', 'Boa'), ('REG', 'Regular'), ('RUIM', 'Ruim')],
    )
    hidrometro_inicial = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    hidrometro_final = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    veiculo_placa = models.CharField('Placa do veículo', max_length=10, blank=True)
    numero_lacre = models.CharField('Nº do lacre', max_length=30, blank=True)
    peso_caixa_kg = models.CharField(
        'Peso por caixa', max_length=5, blank=True,
        choices=[('18', '18 Kg'), ('20', '20 Kg'), ('23', '23 Kg'), ('25', '25 Kg')],
    )
    quantidade_caixas = models.IntegerField(null=True, blank=True)

    @property
    def total_agua_m3(self):
        if self.hidrometro_inicial is not None and self.hidrometro_final is not None:
            return self.hidrometro_final - self.hidrometro_inicial
        return None

    def __str__(self):
        return f"{self.embarcacao.nome} - {self.especie.nome_comum} - {self.quantidade}"


class LoteProduto(TimeStampedModel):
    codigo_lote = models.CharField(max_length=20, unique=True)
    desembarque = models.ForeignKey(Desembarque, on_delete=models.CASCADE)
    especie = models.ForeignKey(Especie, on_delete=models.CASCADE)
    peso_liquido = models.DecimalField(max_digits=10, decimal_places=2)
    qualidade = models.CharField(
        choices=[('FR', 'Fresco'), ('CO', 'Congelado'), ('IN', 'Inteiro'), ('FI', 'File')],
        max_length=10,
    )
    status_estoque = models.CharField(
        choices=[('N', 'No Estoque'), ('P', 'Processado'), ('E', 'Expedido')],
        max_length=10,
    )

    def __str__(self):
        return self.codigo_lote


class Processamento(TimeStampedModel):
    lote_origem = models.ForeignKey(
        LoteProduto, on_delete=models.CASCADE, related_name='processamentos_origem'
    )
    lote_resultado = models.ForeignKey(
        LoteProduto, on_delete=models.CASCADE, related_name='processamentos_gerados'
    )
    tipo_processamento = models.CharField(
        choices=[('F', 'Filetagem'), ('S', 'Salga'), ('C', 'Congelamento')],
        max_length=10,
    )
    data_hora = models.DateTimeField()

    def __str__(self):
        return f"{self.lote_origem.codigo_lote} - {self.tipo_processamento}"


class EstabelecimentoSIF(TimeStampedModel):
    codigo_sif = models.CharField(max_length=20, unique=True)
    nome = models.CharField(max_length=100)
    cnpj = models.CharField(max_length=20, blank=True)
    endereco = models.CharField(max_length=150, blank=True)

    def __str__(self):
        return f"{self.nome} (SIF {self.codigo_sif})"


class Armazenamento(TimeStampedModel):
    nome_local = models.CharField(max_length=50, unique=True)
    tipo = models.CharField(
        choices=[('CF', 'Camara Fria'), ('CS', 'Camara Seca'), ('CO', 'Corredor')],
        max_length=10,
    )
    capacidade_kg = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    def __str__(self):
        return self.nome_local


class MovimentacaoEstoque(TimeStampedModel):
    lote = models.ForeignKey(LoteProduto, on_delete=models.CASCADE, related_name='movimentacoes')
    local = models.ForeignKey(Armazenamento, on_delete=models.PROTECT, related_name='movimentacoes')
    tipo_movimentacao = models.CharField(
        choices=[('E', 'Entrada'), ('T', 'Transferencia'), ('S', 'Saida')],
        max_length=10,
    )
    data_hora = models.DateTimeField()
    temperatura_c = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    def __str__(self):
        return f"{self.lote.codigo_lote} - {self.tipo_movimentacao} - {self.local.nome_local}"


class Remessa(TimeStampedModel):
    lotes = models.ManyToManyField(LoteProduto)
    data_hora_saida = models.DateTimeField()
    destinatario_sif = models.ForeignKey(
        EstabelecimentoSIF, on_delete=models.PROTECT, related_name='remessas_recebidas',
        null=True, blank=True,
        help_text='Deixe em branco para venda avulsa (comprador sem estabelecimento SIF) e preencha Nome do Comprador.',
    )
    nome_comprador = models.CharField(
        max_length=100, blank=True,
        help_text='Obrigatório quando não há destinatário SIF (venda no salão de comercialização).',
    )
    nota_fiscal_saida = models.CharField(max_length=20)
    dados_transporte = models.CharField(max_length=100)
    tipo_veiculo = models.CharField(
        max_length=15, blank=True,
        choices=[
            ('CAMINHAO', 'Caminhão'),
            ('UTILITARIO', 'Utilitário'),
            ('CARRO', 'Carro de passeio'),
            ('OUTRO', 'Outro'),
        ],
    )
    placa_veiculo = models.CharField(max_length=10, blank=True)
    numero_lacre = models.CharField('Nº do lacre', max_length=30, blank=True)

    def __str__(self):
        destino = self.destinatario_sif or self.nome_comprador or 'Sem destinatário'
        return f"Remessa {self.id} - Destinatario: {destino}"


class Documento(TimeStampedModel):
    tipo_documento = models.CharField(
        choices=[('GTA', 'Guia de Transito Animal'), ('FOP', 'Formulario de Origem do Pescado')],
        max_length=10,
    )
    numeracao = models.CharField(max_length=30)
    data_emissao = models.DateTimeField()
    remessa = models.ForeignKey(
        Remessa, on_delete=models.CASCADE, null=True, blank=True, related_name='documentos'
    )
    lote = models.ForeignKey(
        LoteProduto, on_delete=models.CASCADE, null=True, blank=True, related_name='documentos'
    )

    def __str__(self):
        return f"{self.tipo_documento} {self.numeracao}"


class Tarifa(TimeStampedModel):
    servico = models.CharField(max_length=100)
    categoria = models.CharField(
        max_length=15,
        choices=[
            ('PRINCIPAL', 'Serviço Principal'),
            ('SECUNDARIO', 'Serviço Secundário'),
            ('ACOSTAGEM', 'Acostagem'),
            ('BENEFICIAMENTO', 'Beneficiamento de Pescado'),
            ('ACESSORIA', 'Atividade Acessória'),
        ],
    )
    unidade_cobranca = models.CharField(
        max_length=20,
        choices=[
            ('M3', 'M³'),
            ('KW', 'KW/hora'),
            ('TON', 'Tonelada'),
            ('KG', 'Kg'),
            ('HORA', 'Hora'),
            ('LITRO', 'Litro'),
            ('DIA', 'Dia'),
            ('METRO_LINEAR_HORA', 'Metro linear de cais/hora'),
            ('UNIDADE', 'Unidade'),
        ],
    )
    valor = models.DecimalField(max_digits=10, decimal_places=2)
    vigente_desde = models.DateField()
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Tarifa'
        verbose_name_plural = 'Tarifas'

    def __str__(self):
        return f"{self.servico} ({self.get_unidade_cobranca_display()}) - R$ {self.valor}"