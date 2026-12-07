from django.conf import settings
from django.contrib import messages
from django.shortcuts import redirect, resolve_url
from django.utils.http import url_has_allowed_host_and_scheme


def csrf_failure(request, reason=''):
    """Substitui a tela 403 de CSRF por um redirecionamento amigável.

    Casos comuns: clique duplo em "Entrar" (o 1º envio já logou e trocou o
    token) ou página aberta há muito tempo com token vencido.
    """
    login_url = resolve_url(settings.LOGIN_URL)

    # Clique duplo no login: o usuário já está autenticado, segue para o sistema
    if request.user.is_authenticated and request.path == login_url:
        return redirect(settings.LOGIN_REDIRECT_URL)

    messages.error(
        request,
        'Sua sessão expirou ou o formulário foi enviado duas vezes. Tente novamente.',
    )

    # Volta para a página de onde o formulário foi enviado (só se for deste site)
    destino = request.META.get('HTTP_REFERER', '')
    if not url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        destino = login_url
    return redirect(destino)
