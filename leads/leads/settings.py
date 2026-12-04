from __future__ import absolute_import

import os
import logging

import sentry_sdk
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.django import DjangoIntegration

from boto3.session import Session

from celery.schedules import crontab

from django.utils.log import DEFAULT_LOGGING

from django.contrib.messages import constants as message_constants
from django.contrib.messages import constants as messages

# from storage import S3Boto3Storage

from datetime import timedelta

MESSAGE_TAGS = {
    messages.DEBUG: 'alert-info',
    messages.INFO: 'alert-info',
    messages.SUCCESS: 'alert-success',
    messages.WARNING: 'alert-warning',
    messages.ERROR: 'alert-danger',
}

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET_KEY = os.environ['SECRET_KEY']
DEBUG = os.environ.get('DEBUG_CHECK', 'False') == 'True'

VISIT_BOOKING_AUDIT_START_AT = os.environ.get('VISIT_BOOKING_AUDIT_START_AT', '')


def sanitize_sentry_event(event, hint):
    request_data = event.get('request', {})
    headers = request_data.get('headers', {})

    for header in ('Authorization', 'Cookie', 'X-Api-Key', 'X-Auth-Token'):
        headers.pop(header, None)

    return event


SENTRY_DSN = os.environ.get('SENTRY_DSN')

if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(),
            CeleryIntegration(),
        ],
        environment=os.environ.get(
            'SENTRY_ENVIRONMENT',
            'development' if DEBUG else 'production',
        ),
        send_default_pii=False,
        traces_sample_rate=0.0,
        profiles_sample_rate=0.0,
        before_send=sanitize_sentry_event,
    )


ALLOWED_HOSTS = ['*'] if DEBUG else ['app.proxia.local', 'admin.proxia.local', 'localhost', '127.0.0.1']

# Whether to use a secure cookie for the CSRF cookie
# https://docs.djangoproject.com/en/3.2/ref/settings/#csrf-cookie-secure
CSRF_COOKIE_SECURE = not DEBUG

# The value of the SameSite flag on the CSRF cookie
# https://docs.djangoproject.com/en/3.2/ref/settings/#csrf-cookie-samesite
CSRF_COOKIE_SAMESITE = 'Lax' if DEBUG else 'Strict'

SESSION_COOKIE_SECURE = not DEBUG

# ALB termina o TLS e repassa pro Traefik em HTTP puro — Django precisa confiar
# no X-Forwarded-Proto (enviado pelo ALB) pra saber se o request original do
# cliente foi HTTPS.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
# Reativado em 2026-08-17 depois de corrigir o Traefik (core-traefik-1) pra
# confiar no X-Forwarded-Proto do ALB via --entrypoints.web.forwardedHeaders.trustedIPs=10.0.0.0/16
# (antes causava loop de redirect infinito — /auth/login/, /bff-mobile/v1/).
SECURE_SSL_REDIRECT = not DEBUG
# O healthcheck interno do container bate em http://localhost:8000/health/
# direto (sem passar pelo ALB/Traefik, sem X-Forwarded-Proto) — sem essa
# exceção o redirect quebraria o healthcheck, já que o container não serve TLS.
SECURE_REDIRECT_EXEMPT = [r'^health/$']
# Valor inicial baixo de propósito — subir pra 31536000 (1 ano) só depois de
# confirmar por alguns dias que o redirect não quebra nada (app mobile, CI etc).
SECURE_HSTS_SECONDS = 0 if DEBUG else 3600
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG

CSRF_TRUSTED_ORIGINS = ['http://127.0.0.1','https://.proxia.local', 'https://app.proxia.local', 'http://.localhost', 'http://127.0.0.1', 'http://[::1]', 'https://[::1]', 'http://10.42.*.*', 'https://10.42.*.*', '://','http://100.98.226.21']
if DEBUG:
    CSRF_TRUSTED_ORIGINS.extend([
        'http://localhost:8010',
        'http://127.0.0.1:8010',
    ])
INTERNAL_IPS = ['127.0.0.1']

INSTALLED_APPS = [
    'leads.admin.PlatformAdminConfig',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.humanize',
    'collectfasta',
    'django.contrib.staticfiles',
    'clients.apps.ClientsConfig',
    'chats.apps.ChatsConfig',
    'providers.apps.ProvidersConfig',
    'rest_framework',
    'rest_framework.authtoken',
    'blog',
    'pages',
    'trainings',
    'corsheaders',
    'preventconcurrentlogins',
    'distributions',
    'celery',
    'django_user_agents',
    'website',
    'bff_mobile',
    'bff_crm',
    'salesmanagement',
    'realestate.apps.RealestateConfig',
    'api'
]

# Default primary key field type
# See: https://docs.djangoproject.com/en/stable/ref/settings/#default-auto-field
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'clients.middleware.AdminHostRestrictionMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'clients.middleware.CompanyTimezoneMiddleware',
    'clients.middleware.ReceptionistAccessMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    #CUSTONS
    'preventconcurrentlogins.middleware.PreventConcurrentLoginsMiddleware',
    'django_user_agents.middleware.UserAgentMiddleware',
    'clients.middleware.ActiveUserMiddleware'
]

# Security WAF - Ativado apenas em ambiente de desenvolvimento/teste
# Em produção, usar AWS WAF ou outros serviços gerenciados
ENABLE_CUSTOM_WAF = os.environ.get('ENABLE_CUSTOM_WAF', 'False') == 'True'
if ENABLE_CUSTOM_WAF:
    try:
        from leads.security_middleware import SecurityWAFMiddleware
        # Adiciona WAF como primeiro middleware customizado
        MIDDLEWARE.insert(1, 'leads.security_middleware.SecurityWAFMiddleware')
    except ImportError:
        import warnings
        warnings.warn("Custom WAF middleware não encontrado. Continuando sem ele.")
        pass

# Janela (em dias) usada pela checagem de duplicidade de lead por telefone
# dentro da mesma Company (ver chats/duplicate_lead.py).
DUPLICATE_LEAD_PHONE_WINDOW_DAYS = int(os.environ.get('DUPLICATE_LEAD_PHONE_WINDOW_DAYS', '90'))

ROOT_URLCONF = 'leads.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        }
    },
    
]

WSGI_APPLICATION = 'leads.wsgi.application'

# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.environ['DB_NAME'],
        'USER': os.environ['DB_USER'],
        'PASSWORD': os.environ['DB_PASSWORD'],
        'HOST': os.environ['DB_HOST'],
        'PORT': os.environ['DB_PORT'],
        'CONN_MAX_AGE': 600,
        'OPTIONS': {
            'options': '-c statement_timeout=5000',
        }
    }
}

redis_url = 'redis://%s:6379' % os.environ['REDIS_URL']

CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": redis_url + '/web_public1',
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient"
        },
        "KEY_PREFIX": "proxia.cache"
    },
    "collectfasta": {
        "BACKEND": "django_redis.cache.RedisCache",
        'TIMEOUT': None,
        "LOCATION": redis_url + '/web_public1',
        "OPTIONS": {
            "CLIENT_CLASS": "django_redis.client.DefaultClient",
            "MAX_ENTRIES": 1000
        },
        "KEY_PREFIX": "proxia.static.assets"
    }
}

CELERY_BROKER_URL = redis_url
CELERY_RESULT_BACKEND = redis_url
CELERY_ACCEPT_CONTENT = ['application/json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = "Etc/GMT+3"

# ═══ CELERY BEAT — Tarefas agendadas ═══
CELERY_BEAT_SCHEDULE = {
    # 23:50 — Atualiza lista de empreendimentos (CONTINUA)
    'sync-netiv-enterprises-daily': {
        'task': 'pages.tasks.sync_netiv_enterprises_task',
        'schedule': crontab(hour=23, minute=50),
    },
    'dispatch-ta-companies': {
        'task': 'distributions.tasks.dispatch_ta_companies',
        'schedule': 15.0,
        'options': {'expires': 14},
    },
    # ❌ REMOVIDO — leads agora chegam via push do NETIV (loop de 10s).
    # O endpoint sync on-demand (botão admin) continua disponível como
    # rede de segurança manual, caso precise reprocessar uma janela.
    # 'sync-netiv-leads-daily': {
    #     'task': 'pages.tasks.sync_netiv_leads_daily',
    #     'schedule': crontab(hour=0, minute=0),
    # },
}

REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework.authentication.BasicAuthentication',
    ),
    'EXCEPTION_HANDLER': 'rest_framework.views.exception_handler'
}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'trace_context': {
            '()': 'leads.log_filters.TraceContextFilter',
        },
    },
    'formatters': {
        'verbose': {
            'format': '[{levelname}] {asctime} {module}{trace_ctx} {message}',
            'style': '{',
        },
        'security': {
            'format': '[SECURITY] {asctime} {levelname}{trace_ctx} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'level': 'DEBUG',
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
            'filters': ['trace_context'],
        },
        'security_console': {
            'level': 'INFO',
            'class': 'logging.StreamHandler',
            'formatter': 'security',
            'filters': ['trace_context'],
        },
    },
    'loggers': {
        'security': {
            'handlers': ['security_console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
    'root': {
        'level': 'INFO',
        'handlers': ['console']
    },
}
# Password validation
# https://docs.djangoproject.com/en/1.10/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

                        
# Internationalization
# https://docs.djangoproject.com/en/1.10/topics/i18n/

# Number of seconds of inactivity before a user is marked offline
USER_ONLINE_TIMEOUT = 300
# Number of seconds that we will keep track of inactive users for before 
# their last seen is removed from the cache
USER_LASTSEEN_TIMEOUT = 60 * 60 * 24 * 7

LANGUAGE_CODE = 'pt-BR'

TIME_ZONE = 'America/New_York'
USE_I18N = True
USE_TZ = True

# E-MAIL HOST
EMAIL_BACKEND = os.environ.get(
    'EMAIL_BACKEND',
    'django.core.mail.backends.console.EmailBackend',
)
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '25'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'False') == 'True'

CORS_ALLOWED_ORIGINS = [
    'https://app.proxia.local',
]

SESSION_ENGINE = "django.contrib.sessions.backends.cache" 

COLLECTFASTA_STRATEGY = 'collectfasta.strategies.boto3.Boto3Strategy'
COLLECTFASTA_THREADS = 20
COLLECTFASTA_CACHE = 'collectfasta'

if DEBUG:
    STATIC_URL = "/static/"
    STATICFILES_DIRS = [
        ('pages', os.path.join(BASE_DIR, 'pages/static')),
    ]
else:
    AWS_ACCESS_KEY_ID = os.environ['S3_ACCESS_KEY']
    AWS_SECRET_ACCESS_KEY = os.environ['S3_SECRET_KEY']
    AWS_STORAGE_BUCKET_NAME = os.environ['S3_ASSETS_BUCKET']
    AWS_DEFAULT_ACL = 'public-read'
    AWS_S3_CUSTOM_DOMAIN = '%s.s3.amazonaws.com' % AWS_STORAGE_BUCKET_NAME
    AWS_S3_OBJECT_PARAMETERS = {'CacheControl': 'max-age=86400'}
    AWS_LOCATION = 'static'
    
    STATICFILES_DIRS = [
        ('pages', os.path.join(BASE_DIR, 'pages/static')),
    ]
    
    STATIC_URL = 'https://%s/%s/' % (AWS_S3_CUSTOM_DOMAIN, AWS_LOCATION)
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
        },
    }

    
GOOGLE_MAPS_API_KEY = os.environ.get('GOOGLE_MAPS_API_KEY', '')

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(os.path.dirname(__file__), 'media')

try:
    from local_settings import *
except ImportError:
    pass
