"""Falha de CSRF deve redirecionar com aviso, não mostrar a tela 403."""
import pytest
from django.contrib.auth.models import User
from django.test import Client


@pytest.fixture
def csrf_client():
    # enforce_csrf_checks=True: o client de teste normalmente ignora o CSRF
    return Client(enforce_csrf_checks=True)


@pytest.mark.django_db
def test_login_sem_token_volta_para_login_com_aviso(csrf_client):
    resp = csrf_client.post('/accounts/login/', {'username': 'x', 'password': 'y'})
    assert resp.status_code == 302
    assert resp['Location'] == '/accounts/login/'

    pagina = csrf_client.get(resp['Location'])
    assert 'Sua sessão expirou' in pagina.content.decode()


@pytest.mark.django_db
def test_clique_duplo_no_login_ja_autenticado_vai_para_inicio(csrf_client):
    User.objects.create_user('fiscal', password='senha123')
    csrf_client.login(username='fiscal', password='senha123')

    resp = csrf_client.post('/accounts/login/', {'username': 'fiscal', 'password': 'senha123'})
    assert resp.status_code == 302
    assert resp['Location'] == '/'


@pytest.mark.django_db
def test_referer_externo_nao_e_usado(csrf_client):
    resp = csrf_client.post(
        '/accounts/login/', {}, HTTP_REFERER='https://site-malicioso.com/'
    )
    assert resp['Location'] == '/accounts/login/'
