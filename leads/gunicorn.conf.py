import os


def post_fork(server, worker):
    # Instrumentação OpenTelemetry (CloudWatch Application Signals) é
    # inicializada dentro de cada worker, depois do fork — e não no master via
    # `opentelemetry-instrument` — porque as threads de export do SDK não
    # sobrevivem ao fork. Sem --preload, o Django só é importado depois deste
    # hook, então o middleware de tracing entra antes do app carregar.
    # Ver docs/decisions/004-cloudwatch-application-signals.md
    if os.environ.get('OTEL_AWS_APPLICATION_SIGNALS_ENABLED', '').lower() != 'true':
        return

    from opentelemetry.instrumentation.auto_instrumentation import initialize

    initialize()
    server.log.info('OpenTelemetry (Application Signals) inicializado no worker %s', worker.pid)
