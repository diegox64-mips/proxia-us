from django.core.validators import MinValueValidator, RegexValidator
from django.db import models


class Property(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        ACTIVE = 'active', 'Active'
        UNDER_CONTRACT = 'under_contract', 'Under contract'
        CLOSED = 'closed', 'Closed'
        OFF_MARKET = 'off_market', 'Off market'

    central = models.ForeignKey('clients.Central', on_delete=models.PROTECT, related_name='us_properties')
    company = models.ForeignKey('clients.Company', on_delete=models.PROTECT, related_name='us_properties')
    development = models.ForeignKey('salesmanagement.Empreendimento', null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='us_properties')
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.DRAFT)
    property_type = models.CharField(max_length=32, default='single_family')
    street_address = models.CharField(max_length=255)
    city = models.CharField(max_length=120)
    state = models.CharField(max_length=2, validators=[RegexValidator(r'^[A-Z]{2}$')])
    zip_code = models.CharField(max_length=10, validators=[RegexValidator(r'^\d{5}(-\d{4})?$')])
    bedrooms = models.PositiveSmallIntegerField(null=True, blank=True)
    bathrooms = models.DecimalField(max_digits=4, decimal_places=1, null=True, blank=True,
                                    validators=[MinValueValidator(0)])
    price_usd = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    mls_number = models.CharField(max_length=40, blank=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [models.Index(fields=['central', 'company', 'status'])]

    def clean(self):
        from django.core.exceptions import ValidationError
        errors = {}
        if self.company_id and self.central_id and self.company.central_id != self.central_id:
            errors['company'] = 'A equipe deve pertencer à mesma central.'
        if self.development_id and self.central_id and self.development.central_id != self.central_id:
            errors['development'] = 'O empreendimento deve pertencer à mesma central.'
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f'{self.street_address}, {self.city}, {self.state}'


class BuyerPreference(models.Model):
    central = models.ForeignKey('clients.Central', on_delete=models.CASCADE, related_name='buyer_preferences')
    company = models.ForeignKey('clients.Company', on_delete=models.CASCADE, related_name='buyer_preferences')
    lead = models.ForeignKey('chats.Context', on_delete=models.CASCADE, related_name='buyer_preferences')
    min_price_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    max_price_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    city = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=2, blank=True)
    min_bedrooms = models.PositiveSmallIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def clean(self):
        from django.core.exceptions import ValidationError
        errors = {}
        if self.company_id and self.central_id and self.company.central_id != self.central_id:
            errors['company'] = 'A equipe deve pertencer à mesma central.'
        if self.lead_id and (self.lead.central_id != self.central_id or
                             (self.lead.company_id and self.lead.company_id != self.company_id)):
            errors['lead'] = 'O lead deve pertencer à mesma central e equipe.'
        if self.min_price_usd and self.max_price_usd and self.min_price_usd > self.max_price_usd:
            errors['max_price_usd'] = 'O preço máximo deve ser maior que o mínimo.'
        if errors:
            raise ValidationError(errors)


class RealEstateDeal(models.Model):
    class Kind(models.TextChoices):
        BUYER = 'buyer', 'Buyer'
        SELLER = 'seller', 'Seller'

    class Stage(models.TextChoices):
        NEW = 'new', 'New'
        QUALIFIED = 'qualified', 'Qualified'
        TOURING = 'touring', 'Touring'
        OFFER = 'offer', 'Offer'
        OFFER_ACCEPTED = 'offer_accepted', 'Offer accepted'
        EARNEST_MONEY = 'earnest_money', 'Earnest money deposited'
        DUE_DILIGENCE = 'due_diligence', 'Due diligence / inspection'
        APPRAISAL = 'appraisal', 'Appraisal'
        FINANCING = 'financing', 'Mortgage / financing'
        CLOSING = 'closing', 'Closing'
        CLOSED = 'closed', 'Closed'
        LOST = 'lost', 'Lost'

    class FinancingType(models.TextChoices):
        CASH = 'cash', 'Cash'
        CONVENTIONAL = 'conventional', 'Conventional'
        FHA = 'fha', 'FHA'
        VA = 'va', 'VA'
        USDA = 'usda', 'USDA'
        OTHER = 'other', 'Other'

    central = models.ForeignKey('clients.Central', on_delete=models.PROTECT, related_name='real_estate_deals')
    company = models.ForeignKey('clients.Company', on_delete=models.PROTECT, related_name='real_estate_deals')
    lead = models.ForeignKey('chats.Context', on_delete=models.PROTECT, related_name='real_estate_deals')
    property = models.ForeignKey(Property, null=True, blank=True, on_delete=models.SET_NULL, related_name='deals')
    assigned_to = models.ForeignKey('clients.User', null=True, blank=True, on_delete=models.SET_NULL, related_name='real_estate_deals')
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.BUYER)
    stage = models.CharField(max_length=24, choices=Stage.choices, default=Stage.NEW)
    offer_amount_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                           validators=[MinValueValidator(0)])
    earnest_money_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                            validators=[MinValueValidator(0)])
    earnest_money_due = models.DateField(null=True, blank=True)
    earnest_money_deposited_on = models.DateField(null=True, blank=True)
    financing_type = models.CharField(max_length=16, choices=FinancingType.choices, blank=True)
    loan_amount_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True,
                                         validators=[MinValueValidator(0)])
    lender_name = models.CharField(max_length=180, blank=True)
    escrow_company = models.CharField(max_length=180, blank=True)
    escrow_opened_on = models.DateField(null=True, blank=True)
    inspection_due = models.DateField(null=True, blank=True)
    appraisal_due = models.DateField(null=True, blank=True)
    financing_approval_due = models.DateField(null=True, blank=True)
    closing_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        indexes = [models.Index(fields=['central', 'company', 'stage'])]

    def clean(self):
        from django.core.exceptions import ValidationError
        errors = {}
        if self.company_id and self.central_id and self.company.central_id != self.central_id:
            errors['company'] = 'A equipe deve pertencer à mesma central.'
        if self.lead_id and (self.lead.central_id != self.central_id or
                             (self.lead.company_id and self.lead.company_id != self.company_id)):
            errors['lead'] = 'O lead deve pertencer à mesma central e equipe.'
        if self.assigned_to_id and (self.assigned_to.central_id != self.central_id or
                                    self.assigned_to.company_id != self.company_id):
            errors['assigned_to'] = 'O responsável deve pertencer à mesma equipe.'
        if self.property_id and (self.property.central_id != self.central_id or self.property.company_id != self.company_id):
            errors['property'] = 'O imóvel deve pertencer à mesma equipe.'
        if errors:
            raise ValidationError(errors)


class DealStageEvent(models.Model):
    deal = models.ForeignKey(RealEstateDeal, on_delete=models.CASCADE, related_name='stage_events')
    from_stage = models.CharField(max_length=24, blank=True)
    to_stage = models.CharField(max_length=24, choices=RealEstateDeal.Stage.choices)
    changed_by = models.ForeignKey('clients.User', null=True, on_delete=models.SET_NULL)
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']


class FollowUpTask(models.Model):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        DONE = 'done', 'Done'
        CANCELLED = 'cancelled', 'Cancelled'

    central = models.ForeignKey('clients.Central', on_delete=models.CASCADE)
    company = models.ForeignKey('clients.Company', on_delete=models.CASCADE)
    deal = models.ForeignKey(RealEstateDeal, on_delete=models.CASCADE, related_name='follow_ups')
    assigned_to = models.ForeignKey('clients.User', null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=180)
    due_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey('clients.User', null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='completed_real_estate_followups')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['status', 'due_at']
        indexes = [models.Index(fields=['central', 'company', 'status', 'due_at'])]

    def clean(self):
        from django.core.exceptions import ValidationError
        errors = {}
        if self.deal_id and (self.deal.central_id != self.central_id or self.deal.company_id != self.company_id):
            errors['deal'] = 'A oportunidade deve pertencer à mesma equipe.'
        if self.assigned_to_id and (self.assigned_to.central_id != self.central_id or
                                    self.assigned_to.company_id != self.company_id):
            errors['assigned_to'] = 'O responsável deve pertencer à mesma equipe.'
        if errors:
            raise ValidationError(errors)


class CommunicationConsent(models.Model):
    class Channel(models.TextChoices):
        EMAIL = 'email', 'Email'
        SMS = 'sms', 'SMS'
        PHONE = 'phone', 'Phone'

    central = models.ForeignKey('clients.Central', on_delete=models.CASCADE)
    company = models.ForeignKey('clients.Company', on_delete=models.CASCADE)
    lead = models.ForeignKey('chats.Context', on_delete=models.CASCADE, related_name='communication_consents')
    channel = models.CharField(max_length=12, choices=Channel.choices)
    granted = models.BooleanField(default=False)
    source = models.CharField(max_length=120, blank=True)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-recorded_at']

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.lead_id and (self.lead.central_id != self.central_id or
                             (self.lead.company_id and self.lead.company_id != self.company_id)):
            raise ValidationError({'lead': 'O lead deve pertencer à mesma central e equipe.'})
