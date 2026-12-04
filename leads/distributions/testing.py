from django.db import connections


class UnboundedFlushMixin:
    """Evita que o statement_timeout global derrube o flush do TransactionTestCase."""

    def _fixture_teardown(self):
        for alias in self._databases_names(include_mirrors=False):
            with connections[alias].cursor() as cursor:
                cursor.execute("SET statement_timeout = 0")
                cursor.execute("SET lock_timeout = '30s'")
        try:
            super()._fixture_teardown()
        finally:
            for alias in self._databases_names(include_mirrors=False):
                with connections[alias].cursor() as cursor:
                    cursor.execute("RESET statement_timeout")
                    cursor.execute("RESET lock_timeout")
