from django.core.exceptions import ValidationError
from django.test import TestCase

from distributions.models import DistributionRuntimeConfig


class DistributionRuntimeConfigTests(TestCase):
    def test_defaults_are_available_without_database_row(self):
        from distributions.concurrency import runtime_policy

        policy = runtime_policy()
        self.assertEqual(policy.web_lock_timeout_ms, 1000)
        self.assertEqual(policy.worker_lock_timeout_ms, 200)
        self.assertEqual(policy.statement_timeout_ms, 5000)
        self.assertEqual(policy.worker_batch_size, 25)
        self.assertEqual(policy.worker_round_seconds, 10)

    def test_limits_and_singleton_are_enforced(self):
        config = DistributionRuntimeConfig.objects.create()
        self.assertEqual(config.pk, 1)
        with self.assertRaises(ValidationError):
            DistributionRuntimeConfig(worker_lock_timeout_ms=5000).full_clean()
        duplicate = DistributionRuntimeConfig()
        duplicate.pk = 2
        with self.assertRaises(Exception):
            duplicate.save()
