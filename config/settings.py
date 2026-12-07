from pathlib import Path

import dj_database_url
from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parent.parent

# Lidos do arquivo .env — nunca hardcoded no código
SECRET_KEY = config('SECRET_KEY')
DEBUG       = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config(
    'ALLOWED_HOSTS', default='10.30.101.107,localhost,127.0.0.1', cast=Csv()
)

# O Render injeta o domínio público do serviço nesta variável
RENDER_EXTERNAL_HOSTNAME = config('RENDER_EXTERNAL_HOSTNAME', default='')
if RENDER_EXTERNAL_HOSTNAME:
    ALLOWED_HOSTS.append(RENDER_EXTERNAL_HOSTNAME)

# Origens HTTPS aceitas nos POSTs (login, formulários) — ex: https://app.onrender.com
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())
if RENDER_EXTERNAL_HOSTNAME:
    CSRF_TRUSTED_ORIGINS.append(f'https://{RENDER_EXTERNAL_HOSTNAME}')

# Atrás do proxy HTTPS da hospedagem
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# DATABASE_URL (ex: postgres://user:senha@host:5432/db) tem prioridade;
# sem ela, cai no sqlite local — útil para rodar fora do Docker.
DATABASES = {
    'default': dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=600,
        conn_health_checks=True,
    )
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'pt-br'
TIME_ZONE     = 'America/Fortaleza'
USE_I18N      = True
USE_TZ        = True

STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'   # destino do collectstatic

# WhiteNoise serve os estáticos com DEBUG=False (sem nginx)
STORAGES = {
    'default':     {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage'},
}

# Fotos das pesagens (câmera do tablet)
MEDIA_URL  = 'media/'
MEDIA_ROOT = BASE_DIR / 'media'
# Só para hospedagem de teste sem nginx: o Django serve /media/ mesmo com DEBUG=False
SERVE_MEDIA = config('SERVE_MEDIA', default=False, cast=bool)

LOGIN_REDIRECT_URL  = '/'
LOGOUT_REDIRECT_URL = '/accounts/login/'

# Falha de CSRF (token vencido, clique duplo) volta ao formulário com aviso
# em vez da tela 403 padrão
CSRF_FAILURE_VIEW = 'core.views_csrf.csrf_failure'

# Dados do estabelecimento impressos nas etiquetas das caixas (rotulagem).
# Defina no .env para não precisar alterar código.
ETIQUETA_EMPRESA  = config('ETIQUETA_EMPRESA',  default='Terminal Pesqueiro de Luiz Correia')
ETIQUETA_CNPJ     = config('ETIQUETA_CNPJ',     default='')
ETIQUETA_SIF      = config('ETIQUETA_SIF',      default='')
ETIQUETA_ENDERECO = config('ETIQUETA_ENDERECO', default='Luís Correia - PI')
