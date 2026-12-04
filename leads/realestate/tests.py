from django.core.exceptions import ValidationError
from django.test import TestCase
from django.contrib.auth.models import Group

from clients.models import Central, Company, User
from chats.models import Context
from .matching import find_matching_properties
from .forms import DealForm
from .models import CommunicationConsent, DealStageEvent, Property, RealEstateDeal
from .services import has_current_contact_consent, transition_deal


class RealEstateFlowTests(TestCase):
    def setUp(self):
        self.central = Central.objects.create(name='Test Real Estate')
        self.company = Company.objects.create(central=self.central, name='Team One', active=True)
        self.user = User.objects.create_user(username='agent-test', password='temporary-test-password',
                                             central=self.central, company=self.company)
        Group.objects.get_or_create(name='centrais')[0].user_set.add(self.user)
        self.lead = Context.objects.create(central=self.central, company=self.company, provider='test',
                                           status='A', name='Lead Test')

    def test_deal_stage_transition_is_audited_and_invalid_transition_rejected(self):
        deal = RealEstateDeal.objects.create(central=self.central, company=self.company,
                                             lead=self.lead, assigned_to=self.user)
        transition_deal(deal=deal, new_stage=RealEstateDeal.Stage.QUALIFIED, user=self.user)
        self.assertEqual(deal.stage_events.get().to_stage, RealEstateDeal.Stage.QUALIFIED)
        with self.assertRaises(ValidationError):
            transition_deal(deal=deal, new_stage=RealEstateDeal.Stage.CLOSED, user=self.user)
        self.assertEqual(DealStageEvent.objects.count(), 1)

    def test_transition_service_rejects_user_from_other_team(self):
        deal = RealEstateDeal.objects.create(central=self.central, company=self.company, lead=self.lead)
        other_company = Company.objects.create(central=self.central, name='Team Two', active=True)
        other_user = User.objects.create_user(username='other-agent-test', password='temporary-test-password',
                                              central=self.central, company=other_company)
        with self.assertRaises(ValidationError):
            transition_deal(deal=deal, new_stage=RealEstateDeal.Stage.QUALIFIED, user=other_user)

    def test_matching_only_returns_active_properties_in_preferences(self):
        preference = type('Preference', (), {'central': self.central, 'company': self.company,
            'city': 'Austin', 'state': 'TX', 'min_price_usd': None, 'max_price_usd': None,
            'min_bedrooms': None})()
        active = Property.objects.create(central=self.central, company=self.company,
            status=Property.Status.ACTIVE, property_type='single_family', street_address='1 Main St',
            city='Austin', state='TX', zip_code='78701', price_usd='350000')
        Property.objects.create(central=self.central, company=self.company,
            status=Property.Status.DRAFT, property_type='single_family', street_address='2 Main St',
            city='Austin', state='TX', zip_code='78702', price_usd='350000')
        self.assertEqual(list(find_matching_properties(preference)), [active])

    def test_consent_fails_closed_and_latest_opt_out_wins(self):
        self.assertFalse(has_current_contact_consent(lead=self.lead, channel='sms'))
        CommunicationConsent.objects.create(central=self.central, company=self.company, lead=self.lead,
                                            channel='sms', granted=True, source='test opt-in')
        self.assertTrue(has_current_contact_consent(lead=self.lead, channel='sms'))
        CommunicationConsent.objects.create(central=self.central, company=self.company, lead=self.lead,
                                            channel='sms', granted=False, source='test opt-out')
        self.assertFalse(has_current_contact_consent(lead=self.lead, channel='sms'))

    def test_login_opens_real_estate_page(self):
        response = self.client.post('/auth/login/', {'username': 'agent-test', 'password': 'temporary-test-password'})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.client.session.get('_auth_user_id'))
        self.assertEqual(self.client.get('/real-estate/').status_code, 200)
        data = {
            'action': 'deal', 'lead': self.lead.pk, 'kind': RealEstateDeal.Kind.BUYER,
            'property': '', 'assigned_to': '',
        }
        form = DealForm(data, user=self.user)
        self.assertTrue(form.is_valid(), f'{form.errors}; lead={self.lead.pk}/{self.lead.central_id}/{self.lead.company_id}; '
                        f'lead_choices={list(form.fields["lead"].queryset.values_list("pk", "central_id", "company_id"))}')
        response = self.client.post('/real-estate/', data)
        self.assertEqual(response.status_code, 302)
        deal = RealEstateDeal.objects.get(lead=self.lead)
        self.assertEqual(deal.stage_events.get().to_stage, RealEstateDeal.Stage.NEW)
