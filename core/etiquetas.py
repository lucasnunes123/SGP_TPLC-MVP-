"""
Geração dos códigos impressos nas etiquetas das caixas.

Tudo em SVG gerado no servidor: imprime nítido em qualquer resolução
(impressora térmica de 203 dpi ou laser) e não depende de internet na fábrica.
"""
import io

import qrcode
import qrcode.image.svg
from barcode import Code128
from barcode.writer import SVGWriter


def _somente_svg(texto):
    """Remove a declaração XML/DOCTYPE para o SVG poder ir direto no HTML."""
    return texto[texto.index('<svg'):]


def codigo_barras_svg(valor):
    """
    Code128 sem texto embaixo (o número é impresso em fonte grande pelo template).

    Atenção: o SVG gerado tem largura/altura em mm mas não tem viewBox. Não
    redimensione pelo CSS: o navegador recorta em vez de escalar e o código
    fica ilegível. Para mudar o tamanho, altere module_width/module_height.
    """
    buffer = io.BytesIO()
    Code128(valor, writer=SVGWriter()).write(buffer, options={
        'write_text': False,
        'module_width': 0.33,   # mm por barra fina
        'module_height': 10,    # mm de altura das barras (cabe no rodapé da etiqueta)
        'quiet_zone': 2,        # margem em branco exigida pelos leitores
    })
    return _somente_svg(buffer.getvalue().decode())


def qrcode_svg(texto):
    imagem = qrcode.make(texto, image_factory=qrcode.image.svg.SvgPathImage, border=1)
    return _somente_svg(imagem.to_string(encoding='unicode'))


def conteudo_qr_caixa(caixa):
    """
    Texto do QR: dados principais da etiqueta, legíveis por qualquer celular,
    e com o número da caixa no prefixo CX: (services.extrair_numero_caixa).
    """
    return '|'.join([
        f'CX:{caixa.numero}',
        f'LT:{caixa.lote.codigo_lote}',
        f'PR:{caixa.produto.codigo}',
        f'PL:{caixa.peso_liquido:.3f}',
        f'FAB:{caixa.data_fabricacao:%d/%m/%Y}',
        f'VAL:{caixa.data_validade:%d/%m/%Y}',
    ])
