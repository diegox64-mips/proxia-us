from clients.models import Company
from clients.models import User

from chats.models import ContextHistory
from chats.models import Context
from chats.models import Message
from chats.models import LeadSchedule
from chats.models import Condition
from chats.models import InterestArea

from distributions.models import CampaignFacebookDistribution

from rest_framework import serializers

from zoneinfo import ZoneInfo
from django.conf import settings
from django.utils import timezone


def format_created_at(obj):
    company = getattr(obj, 'company', None)
    if company is None:
        company = getattr(getattr(obj, 'lead', None), 'company', None)
    zone_name = getattr(company, 'time_zone', settings.TIME_ZONE)
    return timezone.localtime(obj.created_date, ZoneInfo(zone_name)).strftime(
        "%m/%d/%Y %I:%M %p",
    )

class ConditionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Condition
        fields = ('id', 'name', 'flow')

class CompanySerializer(serializers.ModelSerializer):
    class Meta:
        model = Company
        fields = ('id', 'name')

class UserSerializer(serializers.ModelSerializer):
    first_name = serializers.CharField(required=False, write_only=False, max_length=255)

    class Meta:
        model = User
        fields = ('id', 'first_name')

class ContextSerializer(serializers.ModelSerializer):
    condition = ConditionSerializer(required=False)
    status = serializers.CharField(required=False)
    provider = serializers.CharField(required=False)
    responsible = UserSerializer()
    created_date_v2 = serializers.SerializerMethodField()

    def get_created_date_v2(self, obj):
        return format_created_at(obj)

    class Meta:
        model = Context
        fields = (
            'id',
            'assignment_revision',
            'status',
            'provider',
            'company',
            'campaign',
            'name',
            'responsible',
            'total_income',
            'condition',
            'created_date',
            'get_TA',
            'created_date_v2'
        )

class MessageSerializer(serializers.ModelSerializer):
    created_date_v2 = serializers.SerializerMethodField()

    def get_created_date_v2(self, obj):
        return format_created_at(obj)

    class Meta:
        model = Message
        fields = (
            'id',
            'content',
            'internal',
            'message_type',
            'media', 
            'created_date',
            'created_date_v2'
        )


class ScheduleSerializer(serializers.ModelSerializer):
    lead = ContextSerializer(read_only=True)
    created_date_v2 = serializers.SerializerMethodField()

    def get_created_date_v2(self, obj):
        return format_created_at(obj)

    class Meta:
        model = LeadSchedule
        fields = (
            'id',
            'lead',
            'publish_at',
            'schedule_type',
            'finished',
            'outcome',
            'is_history',
            'created_date',
            'created_date_v2'
        )

class InterestAreaSerializer(serializers.ModelSerializer):
    class Meta:
        model = InterestArea
        fields = ('id', 'name', 'area')

class ContextDetailsSerializer(serializers.ModelSerializer):
    condition = ConditionSerializer(required=False)
    status = serializers.CharField(required=False)
    provider = serializers.CharField(required=False)
    schedule = ScheduleSerializer(required=False)
    interest_area = InterestAreaSerializer(required=False)
    responsible = UserSerializer()
    created_date_v2 = serializers.SerializerMethodField()

    def get_created_date_v2(self, obj):
        return format_created_at(obj)

    class Meta:
        model = Context
        fields = (
            'id',
            'assignment_revision',
            'status',
            'company',
            'provider',
            'campaign',
            'responsible',
            'interest_area',
            'name',
            'phone',
            'email',
            'condition',
            'total_income',
            'schedule',
            'created_date',
            'created_date_v2'
        )



class ContextHistorySerializer(serializers.ModelSerializer):
    created_date_v2 = serializers.SerializerMethodField()

    def get_created_date_v2(self, obj):
        return format_created_at(obj)

    class Meta:
        model = ContextHistory
        fields = (
            'field',
            'change',
            'responsible',
            'created_date',
            'created_date_v2'
        )

class LeadScheduleSerializer(serializers.ModelSerializer):
    created_date_v2 = serializers.SerializerMethodField()

    def get_created_date_v2(self, obj):
        return format_created_at(obj)

    class Meta:
        model = LeadSchedule
        fields = (
            'id',
            'publish_at',
            'schedule_type',
            'finished',
            'outcome',
            'completion_recorded_at',
            'created_date',
            'created_date_v2'
        )

class CampaignFacebookDistributionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CampaignFacebookDistribution
        fields = (
            'id',
            'name'
        )

class PickerSerializer(serializers.Serializer):
    key = serializers.IntegerField()
    label = serializers.CharField()
    value = serializers.CharField()
