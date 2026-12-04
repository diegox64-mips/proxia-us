from threading import Event, Thread
from unittest import skipUnless

from django.db import close_old_connections, connection, transaction
from django.test import TransactionTestCase

from clients.models import Central, Company, User
from distributions.concurrency import DistributionBusy
from distributions.configuration import update_ta_configuration
from distributions.models import DistributionRuntimeConfig
from distributions.testing import UnboundedFlushMixin


@skipUnless(connection.vendor == 'postgresql', 'Exige PostgreSQL')
class TACompanyIsolationTests(UnboundedFlushMixin, TransactionTestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Central de teste')
        self.company_a = Company.objects.create(
            central=self.central, name='Equipe A', active=True,
        )
        self.company_b = Company.objects.create(
            central=self.central, name='Equipe B', active=True,
        )
        self.actor = User.objects.create_user(
            username='gestor-isolamento@example.test',
            central=self.central,
        )
        DistributionRuntimeConfig.objects.create(web_lock_timeout_ms=100)

    def run_update(self, company_id, finished, errors):
        close_old_connections()
        try:
            update_ta_configuration(company_id, 0, 5, self.actor)
        except Exception as exc:
            errors.append(exc)
        finally:
            connection.close()
            finished.set()

    def test_company_b_saves_before_company_a_transaction_finishes(self):
        finished, errors = Event(), []
        thread = Thread(target=self.run_update, args=(self.company_b.pk, finished, errors))
        try:
            with transaction.atomic():
                update_ta_configuration(self.company_a.pk, 0, 5, self.actor)
                thread.start()
                completed_inside = finished.wait(2)
        finally:
            if thread.ident is not None:
                thread.join(timeout=7)
        self.assertFalse(thread.is_alive())
        self.assertTrue(completed_inside)
        self.assertEqual(errors, [])
        self.company_b.refresh_from_db()
        self.assertEqual(self.company_b.redistribution, 5)
        self.assertEqual(self.company_b.redistribution_version, 1)

    def test_same_company_is_not_partially_updated_on_lock_timeout(self):
        finished, errors = Event(), []
        thread = Thread(target=self.run_update, args=(self.company_a.pk, finished, errors))
        try:
            with transaction.atomic():
                Company.objects.select_for_update().get(pk=self.company_a.pk)
                thread.start()
                completed_inside = finished.wait(2)
        finally:
            if thread.ident is not None:
                thread.join(timeout=7)
        self.assertFalse(thread.is_alive())
        self.assertTrue(completed_inside)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], DistributionBusy)
        self.company_a.refresh_from_db()
        self.assertIsNone(self.company_a.redistribution)
        self.assertEqual(self.company_a.redistribution_version, 0)
