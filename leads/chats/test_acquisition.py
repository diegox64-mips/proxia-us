from types import SimpleNamespace

from django.test import SimpleTestCase

from chats.acquisition import classify_acquisition_channel


def make_lead(provider='teste', origin='unknown', source=''):
    return SimpleNamespace(
        provider=provider,
        strategic_origin=origin,
        source=source,
    )


class ClassifyAcquisitionChannelTests(SimpleTestCase):
    def test_maps_known_entry_paths_to_a_channel(self):
        cases = [
            (make_lead('fb_mkt', 'manual', 'a' * 32), 'manual'),
            (make_lead('ia-luna', 'manual'), 'manual'),
            (make_lead('netiv_ia', 'netiv', 'Netiv IA'), 'netiv'),
            (make_lead('netiv_sync'), 'netiv'),
            (make_lead('fb_mkt', 'imported', '123'), 'meta'),
            (make_lead('off', 'imported'), 'manual'),
            (make_lead('fb_mkt', 'meta', '987654'), 'meta'),
            (make_lead('fb_mkt', 'unknown', '987654'), 'meta'),
            (make_lead('fb_mkt', 'unknown', '0f' * 16), 'manual'),
            (make_lead('site', 'unknown', 'b' * 32), 'landing_page'),
            (make_lead('carteira-corretor'), 'manual'),
            (make_lead('portal-desconhecido'), 'outros'),
        ]

        for lead, expected in cases:
            with self.subTest(
                provider=lead.provider,
                origin=lead.strategic_origin,
                source=lead.source,
            ):
                self.assertEqual(
                    classify_acquisition_channel(lead),
                    expected,
                )
