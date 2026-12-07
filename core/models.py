from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Sum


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


class Fornecedor(TimeStampedModel):
    """
    Quem vende/entrega o pescado ao terminal: pescador (PF), cooperativa,
    armador ou atravessador que chega de caminhão (PJ).
    """
    TIPO_PF = 'PF'
    TIPO_PJ = 'PJ'
    tipo_pessoa = models.CharField(
        'Tipo de pessoa', max_length=2, default=TIPO_PJ,
        choices=[(TIPO_PF, 'Pessoa física'), (TIPO_PJ, 'Pessoa jurídica')],
    )
    nome = models.CharField('Nome/Razão social', max_length=120)
    nome_fantasia = models.CharField(max_length=120, blank=True)
    cpf_cnpj = models.CharField('CPF/CNPJ', max_length=20, unique=True, help_text='Pode digitar com ou sem pontuação.')
    inscricao_estadual = models.CharField(max_length=20, blank=True)
    rgp = models.CharField(
        'RGP do pescador', max_length=20, blank=True,
        help_text='Registro Geral da Pesca, quando o fornecedor for pescador profissional.',
    )
    telefone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    endereco = models.CharField(max_length=150, blank=True)
    cidade = models.CharField(max_length=60, blank=True)
    uf = models.CharField('UF', max_length=2, blank=True)
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ['nome']

    def clean(self):
        # Guarda só os dígitos: "12.345.678/0001-90" e "12345678000190" são o mesmo fornecedor
        self.cpf_cnpj = ''.join(c for c in (self.cpf_cnpj or '') if c.isdigit())
        esperado = 11 if self.tipo_pessoa == self.TIPO_PF else 14
        if len(self.cpf_cnpj) != esperado:
            documento = 'CPF' if esperado == 11 else 'CNPJ'
            raise ValidationError({'cpf_cnpj': f'{documento} deve ter {esperado} dígitos.'})

    def __str__(self):
        return self.nome_fantasia or self.nome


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
    fornecedor = models.ForeignKey(
        Fornecedor, on_delete=models.SET_NULL, null=True, blank=True, related_name='embarcacoes',
        help_text='Dono/armador que vende o pescado deste barco. Preenche o fornecedor do desembarque.',
    )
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
    ORIGEM_EMBARCACAO = 'EMB'
    ORIGEM_CAMINHAO = 'CAM'

    tipo_origem = models.CharField(
        'Chegada por', max_length=3, default=ORIGEM_EMBARCACAO,
        choices=[(ORIGEM_EMBARCACAO, 'Embarcação'), (ORIGEM_CAMINHAO, 'Caminhão/Veículo')],
    )
    # PROTECT: apagar uma embarcação/fornecedor não pode apagar o histórico de descargas e lotes
    embarcacao = models.ForeignKey(
        Embarcacao, on_delete=models.PROTECT, null=True, blank=True,
        help_text='Obrigatória quando a chegada for por embarcação.',
    )
    fornecedor = models.ForeignKey(
        Fornecedor, on_delete=models.PROTECT, null=True, blank=True, related_name='desembarques',
        help_text='Obrigatório na chegada por caminhão. Na embarcação, vem do cadastro do barco se ficar em branco.',
    )
    motorista_nome = models.CharField('Motorista', max_length=100, blank=True)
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

    def clean(self):
        erros = {}
        if self.tipo_origem == self.ORIGEM_EMBARCACAO and not self.embarcacao_id:
            erros['embarcacao'] = 'Informe a embarcação.'
        if self.tipo_origem == self.ORIGEM_CAMINHAO:
            if not self.fornecedor_id:
                erros['fornecedor'] = 'Informe o fornecedor que entregou a carga.'
            if not self.veiculo_placa:
                erros['veiculo_placa'] = 'Informe a placa do veículo.'
            if self.embarcacao_id:
                erros['embarcacao'] = 'Chegada por caminhão não tem embarcação; deixe em branco.'
        if erros:
            raise ValidationError(erros)

    def save(self, *args, **kwargs):
        if not self.fornecedor_id and self.embarcacao_id and self.embarcacao.fornecedor_id:
            self.fornecedor_id = self.embarcacao.fornecedor_id
        super().save(*args, **kwargs)

    @property
    def identificador_origem(self):
        """Usado no código do lote: RGP do barco ou F + id do fornecedor (ex.: F0007)."""
        if self.embarcacao_id:
            return self.embarcacao.rgp
        if self.fornecedor_id:
            return f"F{self.fornecedor_id:04d}"
        return 'SEM-ORIGEM'

    @property
    def origem_display(self):
        """Texto para listas: 'Barco X' ou 'Fornecedor Y (caminhão ABC1D23)'."""
        if self.embarcacao_id:
            return str(self.embarcacao)
        if self.fornecedor_id:
            placa = f" (caminhão {self.veiculo_placa})" if self.veiculo_placa else ''
            return f"{self.fornecedor}{placa}"
        return '—'

    def __str__(self):
        return f"{self.origem_display} - {self.especie.nome_comum} - {self.quantidade}"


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

    def _soma_pesagens(self, tipo):
        return self.pesagens.filter(tipo=tipo).aggregate(t=Sum('peso_liquido'))['t'] or Decimal('0')

    @property
    def peso_entrada_kg(self):
        """Soma do peso líquido das pesagens de entrada na linha."""
        return self._soma_pesagens(Pesagem.TIPO_ENTRADA)

    @property
    def peso_processado_kg(self):
        """Soma do peso líquido das pesagens pós-processamento (salão)."""
        return self._soma_pesagens(Pesagem.TIPO_POS)

    @property
    def rendimento_percentual(self):
        """
        Processado ÷ entrada × 100. Ex.: 287 kg entram, 261 kg saem → 90,94 %.
        None quando ainda não há pesagem de entrada (evita divisão por zero).
        """
        entrada = self.peso_entrada_kg
        if not entrada:
            return None
        return (self.peso_processado_kg / entrada * 100).quantize(Decimal('0.01'))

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
        choices=[
            ('CF', 'Camara Fria'),
            ('CS', 'Camara Seca'),
            ('CO', 'Corredor'),
            ('TU', 'Tunel de Congelamento'),
        ],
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

# ══════════════════════════════════════════════════════════════════════════════
# INDÚSTRIA: pesagem → túnel → embalagem (caixa) → câmara → pedido → expedição
# ══════════════════════════════════════════════════════════════════════════════

class Sequencia(models.Model):
    """
    Contador nomeado e seguro para concorrência (ver services.proximo_numero).
    Substitui o padrão 'count() + 1', que gera números repetidos quando dois
    usuários salvam ao mesmo tempo.
    """
    nome = models.CharField(max_length=60, unique=True)
    ultimo_valor = models.PositiveBigIntegerField(default=0)

    def __str__(self):
        return f"{self.nome} = {self.ultimo_valor}"


class Classificacao(TimeStampedModel):
    """Grupo (forma de apresentação) + faixa/calibre. Ex.: Inteiro / 1 a 2 kg."""
    GRUPOS = [
        ('INTEIRO', 'Inteiro'),
        ('EVISCERADO', 'Eviscerado'),
        ('FILE', 'Filé'),
        ('POSTA', 'Posta'),
        ('ESPALMADO', 'Espalmado'),
        ('OUTRO', 'Outro'),
    ]
    grupo = models.CharField(max_length=15, choices=GRUPOS)
    descricao = models.CharField(max_length=50, help_text='Faixa de tamanho/peso. Ex.: "1 a 2 kg", "Grande".')
    ativo = models.BooleanField(default=True)

    class Meta:
        verbose_name = 'Classificação'
        verbose_name_plural = 'Classificações'
        unique_together = [('grupo', 'descricao')]
        ordering = ['grupo', 'descricao']

    def __str__(self):
        return f"{self.get_grupo_display()} - {self.descricao}"


class Recipiente(TimeStampedModel):
    """Basqueta, caixa plástica, monobloco etc. A tara é descontada na pesagem."""
    nome = models.CharField(max_length=50, unique=True)
    tara_kg = models.DecimalField('Tara (kg)', max_digits=6, decimal_places=3)
    ativo = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.nome} ({self.tara_kg} kg)"


class Pesagem(TimeStampedModel):
    """
    Uma leitura de balança. Entrada = peixe chegando na linha.
    Pós-processamento = peixe saindo do salão (já limpo), com túnel de destino.
    peso_liquido = peso_bruto − (tara do recipiente × quantidade de recipientes).
    """
    TIPO_ENTRADA = 'ENT'
    TIPO_POS = 'POS'
    TIPOS = [(TIPO_ENTRADA, 'Entrada na linha'), (TIPO_POS, 'Pós-processamento (salão)')]

    lote = models.ForeignKey(LoteProduto, on_delete=models.PROTECT, related_name='pesagens')
    tipo = models.CharField(max_length=3, choices=TIPOS)
    data_hora = models.DateTimeField()
    linha = models.CharField('Linha', max_length=20, blank=True, help_text='Linha/mesa de processamento.')
    especie = models.ForeignKey(Especie, on_delete=models.PROTECT)
    classificacao = models.ForeignKey(Classificacao, on_delete=models.PROTECT, null=True, blank=True)
    temperatura_c = models.DecimalField('Temperatura (°C)', max_digits=5, decimal_places=2, null=True, blank=True)
    recipiente = models.ForeignKey(Recipiente, on_delete=models.PROTECT, null=True, blank=True)
    quantidade_recipientes = models.PositiveIntegerField(default=1)
    peso_bruto = models.DecimalField('Peso bruto (kg)', max_digits=10, decimal_places=3)
    tara_total = models.DecimalField('Tara total (kg)', max_digits=10, decimal_places=3, editable=False, default=0)
    peso_liquido = models.DecimalField('Peso líquido (kg)', max_digits=10, decimal_places=3, editable=False, default=0)
    tunel = models.ForeignKey(
        Armazenamento, on_delete=models.PROTECT, null=True, blank=True, related_name='pesagens',
        limit_choices_to={'tipo': 'TU'},
        help_text='Túnel de congelamento de destino (pesagem pós-processamento).',
    )
    foto = models.ImageField(upload_to='pesagens/%Y/%m/', blank=True)

    class Meta:
        verbose_name_plural = 'Pesagens'
        ordering = ['-data_hora']

    def calcular_pesos(self):
        tara = (self.recipiente.tara_kg if self.recipiente else Decimal('0')) * self.quantidade_recipientes
        self.tara_total = tara
        self.peso_liquido = (self.peso_bruto or Decimal('0')) - tara

    def clean(self):
        if self.peso_bruto is not None:
            self.calcular_pesos()
            if self.peso_liquido <= 0:
                raise ValidationError({'peso_bruto': 'Peso bruto precisa ser maior que a tara dos recipientes.'})
        if self.tunel_id and self.tipo != self.TIPO_POS:
            raise ValidationError({'tunel': 'Túnel só se aplica à pesagem pós-processamento.'})

    def save(self, *args, **kwargs):
        self.calcular_pesos()  # recalcula sempre: o líquido nunca é digitado
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.lote} - {self.get_tipo_display()} - {self.peso_liquido} kg"


class FechamentoTunel(TimeStampedModel):
    """Marca que o lote terminou o congelamento naquele túnel (libera para embalagem)."""
    lote = models.ForeignKey(LoteProduto, on_delete=models.PROTECT, related_name='fechamentos_tunel')
    tunel = models.ForeignKey(
        Armazenamento, on_delete=models.PROTECT, related_name='fechamentos', limit_choices_to={'tipo': 'TU'},
    )
    data_hora = models.DateTimeField()
    temperatura_final_c = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)

    class Meta:
        verbose_name = 'Fechamento de túnel'
        verbose_name_plural = 'Fechamentos de túnel'
        constraints = [models.UniqueConstraint(fields=['lote', 'tunel'], name='fechamento_unico_lote_tunel')]

    def __str__(self):
        return f"{self.lote} fechado em {self.tunel}"


class Produto(TimeStampedModel):
    """Item vendável = espécie + classificação + embalagem. É o que vai na etiqueta e no pedido."""
    codigo = models.CharField(max_length=20, unique=True)
    descricao = models.CharField(max_length=100)
    especie = models.ForeignKey(Especie, on_delete=models.PROTECT)
    classificacao = models.ForeignKey(Classificacao, on_delete=models.PROTECT, null=True, blank=True)
    embalagem = models.CharField(max_length=50, help_text='Ex.: "Caixa papelão 20 kg", "Saco 1 kg × 10".')
    peso_nominal_kg = models.DecimalField('Peso nominal (kg)', max_digits=8, decimal_places=3)
    validade_dias = models.PositiveIntegerField(default=365, help_text='Usado para calcular a validade da caixa.')
    CONSERVACAO_CONGELADO = 'CONG'
    CONSERVACAO_RESFRIADO = 'RESF'
    conservacao = models.CharField(
        'Conservação', max_length=4, default=CONSERVACAO_CONGELADO,
        choices=[(CONSERVACAO_CONGELADO, 'Congelado'), (CONSERVACAO_RESFRIADO, 'Resfriado')],
    )
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ['descricao']

    @property
    def instrucao_conservacao(self):
        """Texto impresso na etiqueta."""
        if self.conservacao == self.CONSERVACAO_RESFRIADO:
            return 'Conservar resfriado entre 0 °C e 4 °C'
        return 'Conservar congelado a -18 °C ou mais frio'

    def __str__(self):
        return f"{self.codigo} - {self.descricao}"


class Caixa(TimeStampedModel):
    """
    Unidade física rastreável (um volume com etiqueta). O 'numero' vai no
    código de barras; a câmara bloqueia leitura repetida e a expedição só
    aceita caixa em estoque.
    """
    STATUS_EMBALADA = 'EMB'
    STATUS_ESTOQUE = 'EST'
    STATUS_EXPEDIDA = 'EXP'
    STATUS_BAIXADA = 'BXA'
    STATUS = [
        (STATUS_EMBALADA, 'Embalada (aguardando câmara)'),
        (STATUS_ESTOQUE, 'Em estoque'),
        (STATUS_EXPEDIDA, 'Expedida'),
        (STATUS_BAIXADA, 'Baixada (perda/descarte)'),
    ]

    numero = models.CharField(max_length=20, unique=True, editable=False)
    lote = models.ForeignKey(LoteProduto, on_delete=models.PROTECT, related_name='caixas')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT, related_name='caixas')
    peso_liquido = models.DecimalField('Peso líquido (kg)', max_digits=8, decimal_places=3)
    data_fabricacao = models.DateField()
    data_validade = models.DateField(blank=True)
    local = models.ForeignKey(
        Armazenamento, on_delete=models.PROTECT, null=True, blank=True, related_name='caixas',
        help_text='Câmara/local atual. Preenchido na entrada da câmara.',
    )
    posicao = models.CharField(max_length=20, blank=True, help_text='Rua/prateleira/palete dentro da câmara.')
    status = models.CharField(max_length=3, choices=STATUS, default=STATUS_EMBALADA)
    data_entrada_camara = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['status', 'data_validade'])]

    def save(self, *args, **kwargs):
        if not self.data_validade:
            self.data_validade = self.data_fabricacao + timedelta(days=self.produto.validade_dias)
        if not self.numero:
            from .services import gerar_numero_caixa  # import tardio evita ciclo models<->services
            self.numero = gerar_numero_caixa()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Caixa {self.numero}"


class Cliente(TimeStampedModel):
    nome = models.CharField('Nome/Razão social', max_length=120)
    cpf_cnpj = models.CharField('CPF/CNPJ', max_length=20, unique=True)
    inscricao_estadual = models.CharField(max_length=20, blank=True)
    telefone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    endereco = models.CharField(max_length=150, blank=True)
    cidade = models.CharField(max_length=60, blank=True)
    uf = models.CharField('UF', max_length=2, blank=True)
    estabelecimento_sif = models.ForeignKey(
        EstabelecimentoSIF, on_delete=models.SET_NULL, null=True, blank=True,
        help_text='Preencha quando o cliente for um estabelecimento com SIF.',
    )
    ativo = models.BooleanField(default=True)

    class Meta:
        ordering = ['nome']

    def __str__(self):
        return self.nome


class Pedido(TimeStampedModel):
    STATUS_ABERTO = 'ABE'
    STATUS_SEPARACAO = 'SEP'
    STATUS_EXPEDIDO = 'EXP'
    STATUS_FATURADO = 'FAT'
    STATUS_CANCELADO = 'CAN'
    STATUS = [
        (STATUS_ABERTO, 'Aberto'),
        (STATUS_SEPARACAO, 'Em separação'),
        (STATUS_EXPEDIDO, 'Expedido'),
        (STATUS_FATURADO, 'Faturado'),
        (STATUS_CANCELADO, 'Cancelado'),
    ]

    numero = models.PositiveIntegerField(unique=True, editable=False)
    cliente = models.ForeignKey(Cliente, on_delete=models.PROTECT, related_name='pedidos')
    data_pedido = models.DateField()
    condicao_pagamento = models.CharField(max_length=50, blank=True, help_text='Ex.: "À vista", "28 dias".')
    data_entrega = models.DateField(null=True, blank=True)
    endereco_entrega = models.CharField(max_length=150, blank=True)
    observacoes = models.TextField(blank=True)
    status = models.CharField(max_length=3, choices=STATUS, default=STATUS_ABERTO)
    remessa = models.ForeignKey(
        Remessa, on_delete=models.SET_NULL, null=True, blank=True, related_name='pedidos',
        help_text='Remessa (NF, transporte, GTA) gerada ao concluir a expedição.',
    )

    class Meta:
        ordering = ['-numero']

    def save(self, *args, **kwargs):
        if not self.numero:
            from .services import proximo_numero
            self.numero = proximo_numero('pedido')
        super().save(*args, **kwargs)

    @property
    def quantidade_pedida(self):
        return self.itens.aggregate(t=Sum('quantidade_caixas'))['t'] or 0

    @property
    def quantidade_embarcada(self):
        return LeituraExpedicao.objects.filter(item__pedido=self).count()

    @property
    def progresso_percentual(self):
        pedida = self.quantidade_pedida
        return round(self.quantidade_embarcada * 100 / pedida) if pedida else 0

    @property
    def valor_estimado(self):
        return sum((item.valor_estimado for item in self.itens.all()), Decimal('0'))

    def __str__(self):
        return f"Pedido {self.numero} - {self.cliente}"


class ItemPedido(TimeStampedModel):
    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name='itens')
    produto = models.ForeignKey(Produto, on_delete=models.PROTECT)
    quantidade_caixas = models.PositiveIntegerField()
    preco_kg = models.DecimalField('Preço por kg (R$)', max_digits=10, decimal_places=2)

    class Meta:
        verbose_name = 'Item do pedido'
        verbose_name_plural = 'Itens do pedido'
        constraints = [models.UniqueConstraint(fields=['pedido', 'produto'], name='item_unico_produto_pedido')]

    @property
    def quantidade_atendida(self):
        return self.leituras.count()

    @property
    def valor_estimado(self):
        """Pelo peso nominal; antes da expedição ainda não se sabe o peso real."""
        return self.quantidade_caixas * self.produto.peso_nominal_kg * self.preco_kg

    @property
    def valor_real(self):
        """Pelo peso das caixas efetivamente embarcadas."""
        peso = self.leituras.aggregate(t=Sum('caixa__peso_liquido'))['t'] or Decimal('0')
        return peso * self.preco_kg

    def __str__(self):
        return f"{self.quantidade_caixas} x {self.produto}"


class LeituraExpedicao(TimeStampedModel):
    """
    Um 'bip' na expedição. OneToOne em caixa = o banco garante que a mesma
    caixa nunca sai duas vezes, mesmo que a validação da view falhe.
    """
    item = models.ForeignKey(ItemPedido, on_delete=models.PROTECT, related_name='leituras')
    caixa = models.OneToOneField(Caixa, on_delete=models.PROTECT, related_name='leitura_expedicao')

    class Meta:
        verbose_name = 'Leitura de expedição'
        verbose_name_plural = 'Leituras de expedição'

    def __str__(self):
        return f"{self.caixa} -> {self.item.pedido}"
