from django.test import TestCase

from chats.lead_entry_filters import is_invalid_netiv_name, should_reject_netiv_entry
from clients.models import Central


class InvalidNetivNameTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name="Central NETIV")

    def test_rejects_missing_or_phone_only_names(self):
        for name in (None, "", "  ", "11999999999", "+55 (11) 99999-9999", "123", 123):
            with self.subTest(name=name):
                self.assertTrue(is_invalid_netiv_name(name))

    def test_accepts_names(self):
        for name in ("Maria Silva", "João D'Ávila", "Ana 2"):
            with self.subTest(name=name):
                self.assertFalse(is_invalid_netiv_name(name))

    def test_central_flag_defaults_to_disabled(self):
        self.assertFalse(should_reject_netiv_entry(self.central.pk, "123"))
        self.assertFalse(self.central.netiv_reject_invalid_name_enabled)

    def test_enabled_flag_rejects_invalid_name(self):
        Central.objects.filter(pk=self.central.pk).update(
            netiv_reject_invalid_name_enabled=True,
        )
        self.assertTrue(should_reject_netiv_entry(self.central.pk, "123"))
        self.assertFalse(should_reject_netiv_entry(self.central.pk, "Maria Silva"))

    def test_central_without_name_filter_does_not_affect_other_central(self):
        other = Central.objects.create(
            name="Outra central",
            netiv_reject_invalid_name_enabled=True,
        )
        self.assertFalse(should_reject_netiv_entry(self.central.pk, "123"))
        self.assertTrue(should_reject_netiv_entry(other.pk, "123"))
