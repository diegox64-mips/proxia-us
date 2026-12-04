import logging
from contextlib import contextmanager
from time import monotonic

from django.db import OperationalError, connections, transaction

from clients.models import Central
from distributions.models import DistributionRuntimeConfig


logger = logging.getLogger(__name__)


class DistributionBusy(Exception):
    pass


def database_error_code(exc):
    cause = exc.__cause__
    return getattr(cause, 'pgcode', None) or getattr(cause, 'sqlstate', None)


def runtime_policy(using='default'):
    return (
        DistributionRuntimeConfig.objects.using(using).filter(pk=1).first()
        or DistributionRuntimeConfig()
    )


def lock_central_shared(central_id, *, using='default'):
    connection = connections[using]
    if not connection.in_atomic_block:
        raise RuntimeError('O lock da Central exige uma transação.')
    table = connection.ops.quote_name(Central._meta.db_table)
    column = connection.ops.quote_name(Central._meta.pk.column)
    with connection.cursor() as cursor:
        cursor.execute(
            f'SELECT {column} FROM {table} WHERE {column} = %s FOR SHARE',
            [central_id],
        )
        if cursor.fetchone() is None:
            raise Central.DoesNotExist


@contextmanager
def distribution_transaction(
    operation, *, company_id=None, central_id=None,
    background=False, policy=None, using='default',
):
    policy = policy if policy is not None else runtime_policy(using)
    lock_ms = (
        policy.worker_lock_timeout_ms
        if background else policy.web_lock_timeout_ms
    )
    connection = connections[using]
    started = monotonic()
    try:
        with transaction.atomic(using=using):
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT current_setting('lock_timeout'), "
                    "current_setting('statement_timeout'), "
                    "current_setting('application_name')"
                )
                previous = cursor.fetchone()
                cursor.execute(
                    "SELECT set_config('lock_timeout', %s, true), "
                    "set_config('statement_timeout', %s, true), "
                    "set_config('application_name', %s, true)",
                    [
                        f'{lock_ms}ms',
                        f'{policy.statement_timeout_ms}ms',
                        f'proxia:{operation}'[:63],
                    ],
                )
            yield
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('lock_timeout', %s, true), "
                    "set_config('statement_timeout', %s, true), "
                    "set_config('application_name', %s, true)",
                    list(previous),
                )
    except OperationalError as exc:
        code = database_error_code(exc)
        if code not in {'55P03', '57014', '40P01', '40001'}:
            raise
        logger.warning(
            'distribution_operation_aborted operation=%s company_id=%s '
            'central_id=%s sqlstate=%s duration_ms=%d',
            operation, company_id, central_id, code,
            int((monotonic() - started) * 1000),
        )
        raise DistributionBusy(
            'A operação não foi concluída. Aguarde e tente novamente.'
        ) from exc
