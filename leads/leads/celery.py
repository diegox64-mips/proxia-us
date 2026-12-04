from __future__ import absolute_import, unicode_literals

import os
from celery import Celery
from django.conf import settings

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'leads.settings')

redis_url = 'redis://%s:6379' % os.environ['REDIS_URL']
app = Celery('leads', broker=redis_url)

app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks(lambda: settings.INSTALLED_APPS)

# ═══ OpenTelemetry / CloudWatch Application Signals (ver ADR-004) ═══
# Liga só com OTEL_AWS_APPLICATION_SIGNALS_ENABLED=true no env do processo.
_OTEL_ENABLED = os.environ.get('OTEL_AWS_APPLICATION_SIGNALS_ENABLED', '').lower() == 'true'

if _OTEL_ENABLED:
    from celery.signals import (
        after_task_publish,
        before_task_publish,
        task_postrun,
        task_prerun,
        worker_process_init,
    )

    @worker_process_init.connect(weak=False)
    def _init_otel_in_worker_child(**kwargs):
        # Mesmo motivo do post_fork do gunicorn: o SDK sobe dentro de cada
        # processo filho do pool prefork, depois do fork.
        from opentelemetry.instrumentation.auto_instrumentation import initialize

        initialize()

    def _name_celery_remote_service(sender=None, **kwargs):
        # O instrumentor do Celery abre o span PRODUCER num receiver de
        # before_task_publish e o encerra num de after_task_publish. Este
        # receiver fica nos dois signals porque a ordem de registro varia
        # (no gunicorn este módulo é importado de dentro do initialize(),
        # antes do instrumentor do Celery): em um deles o PRODUCER é o span
        # corrente. Sem aws.remote.service o Application Signals mostra o
        # destino como "UnknownRemoteService".
        from opentelemetry import trace

        span = trace.get_current_span()
        if span.is_recording() and getattr(span, 'kind', None) == trace.SpanKind.PRODUCER:
            span.set_attribute('aws.remote.service', 'proxia-celery')
            span.set_attribute('aws.remote.operation', str(sender))

    before_task_publish.connect(_name_celery_remote_service, weak=False)
    after_task_publish.connect(_name_celery_remote_service, weak=False)

    def _name_celery_broker(task=None, **kwargs):
        # Lado do worker: o span CONSUMER (run/<task>) também ganha um
        # "remote" no Application Signals — a fila de onde a task saiu.
        # Mesmo esquema de ordem dos signals do publish acima.
        from opentelemetry import trace

        span = trace.get_current_span()
        if span.is_recording() and getattr(span, 'kind', None) == trace.SpanKind.CONSUMER:
            delivery_info = getattr(getattr(task, 'request', None), 'delivery_info', None) or {}
            queue = delivery_info.get('routing_key') or 'celery'
            span.set_attribute('aws.remote.service', 'celery-broker')
            span.set_attribute('aws.remote.operation', f'consume {queue}')

    task_prerun.connect(_name_celery_broker, weak=False)
    task_postrun.connect(_name_celery_broker, weak=False)
