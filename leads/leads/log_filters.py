import logging


class TraceContextFilter(logging.Filter):
    """Expõe `trace_ctx` (` trace_id=<id>`) para os formatters.

    Com o OpenTelemetry ligado (ver ADR-004), o instrumentor de logging injeta
    `otelTraceID` em cada LogRecord; o CloudWatch usa esse id para ligar a
    linha de log ao trace no X-Ray. Fora de uma requisição instrumentada
    (Celery, dev, OTel desligado) o id não existe ou é "0", e `trace_ctx`
    fica vazio — a linha sai igual a antes.
    """

    def filter(self, record):
        trace_id = getattr(record, 'otelTraceID', '0')
        record.trace_ctx = f' trace_id={trace_id}' if trace_id and trace_id != '0' else ''
        return True
