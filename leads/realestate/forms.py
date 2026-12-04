from django import forms
from clients.models import Company, User
from .models import FollowUpTask, Property, RealEstateDeal
from chats.models import Context


class FriendlyLeadChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.name or obj.email or f'Lead #{obj.pk}'


class FriendlyUserChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return obj.full_name or obj.username


class PropertyForm(forms.ModelForm):
    company = forms.ModelChoiceField(queryset=Company.objects.none(), label='Equipe')

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        if user.is_superuser:
            self.fields['development'].queryset = self.fields['development'].queryset.all()
        else:
            self.fields['development'].queryset = self.fields['development'].queryset.filter(central=user.central)
        if user.is_superuser:
            self.fields['company'].queryset = Company.objects.all()
        elif user.groups.filter(name='centrais').exists():
            self.fields['company'].queryset = Company.objects.filter(central=user.central)
        elif user.company_id:
            self.fields['company'].queryset = Company.objects.filter(pk=user.company_id)
        if user.company_id:
            self.fields['company'].initial = user.company_id

    class Meta:
        model = Property
        fields = ['company', 'property_type', 'status', 'street_address', 'city', 'state', 'zip_code',
                  'bedrooms', 'bathrooms', 'price_usd', 'mls_number', 'description', 'development']


class FollowUpTaskForm(forms.ModelForm):
    assigned_to = FriendlyUserChoiceField(queryset=User.objects.none(), required=False, label='Responsável')

    def __init__(self, *args, user, company, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['assigned_to'].queryset = User.objects.filter(
            central=user.central, company=company, is_active=True,
        )

    class Meta:
        model = FollowUpTask
        fields = ['title', 'due_at', 'assigned_to']
        widgets = {'due_at': forms.DateTimeInput(attrs={'type': 'datetime-local'})}


class DealForm(forms.ModelForm):
    lead = FriendlyLeadChoiceField(queryset=Context.objects.none(), label='Lead')
    assigned_to = FriendlyUserChoiceField(queryset=User.objects.none(), required=False, label='Responsável')

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        leads = Context.objects.filter(central=user.central, company__isnull=False)
        if not user.is_superuser and not user.groups.filter(name='centrais').exists():
            leads = leads.filter(company=user.company)
        self.fields['lead'].queryset = leads.order_by('-id')
        self.fields['property'].queryset = Property.objects.filter(central=user.central)
        self.fields['assigned_to'].queryset = User.objects.filter(central=user.central, is_active=True)
        if user.company_id:
            self.fields['property'].queryset = self.fields['property'].queryset.filter(company=user.company)
            self.fields['assigned_to'].queryset = self.fields['assigned_to'].queryset.filter(company=user.company)

    def clean(self):
        cleaned = super().clean()
        lead, prop, assignee = cleaned.get('lead'), cleaned.get('property'), cleaned.get('assigned_to')
        if lead and prop and prop.company_id != lead.company_id:
            self.add_error('property', 'O imóvel deve pertencer à equipe do lead.')
        if lead and assignee and assignee.company_id != lead.company_id:
            self.add_error('assigned_to', 'O responsável deve pertencer à equipe do lead.')
        return cleaned

    def _post_clean(self):
        lead = self.cleaned_data.get('lead')
        if lead is not None:
            self.instance.central = lead.central
            self.instance.company = lead.company
        super()._post_clean()

    class Meta:
        model = RealEstateDeal
        fields = ['lead', 'property', 'kind', 'assigned_to']


class DealTermsForm(forms.ModelForm):
    class Meta:
        model = RealEstateDeal
        fields = [
            'offer_amount_usd', 'earnest_money_usd', 'earnest_money_due',
            'earnest_money_deposited_on', 'financing_type', 'loan_amount_usd',
            'lender_name', 'escrow_company', 'escrow_opened_on', 'inspection_due',
            'appraisal_due', 'financing_approval_due', 'closing_date',
        ]
        widgets = {
            'earnest_money_due': forms.DateInput(attrs={'type': 'date'}),
            'earnest_money_deposited_on': forms.DateInput(attrs={'type': 'date'}),
            'escrow_opened_on': forms.DateInput(attrs={'type': 'date'}),
            'inspection_due': forms.DateInput(attrs={'type': 'date'}),
            'appraisal_due': forms.DateInput(attrs={'type': 'date'}),
            'financing_approval_due': forms.DateInput(attrs={'type': 'date'}),
            'closing_date': forms.DateInput(attrs={'type': 'date'}),
        }
