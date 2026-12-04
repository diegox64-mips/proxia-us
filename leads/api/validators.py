from rest_framework import serializers


def required(value):
    if value is None:
        raise serializers.ValidationError('This field is required')


class LeadUpdateValidation(serializers.Serializer):
    name = serializers.CharField(required=False, allow_null=True)
    phone = serializers.CharField(required=False, allow_null=True)
    email = serializers.CharField(required=False, allow_null=True)
    comments = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    schedule = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    total_income = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, allow_null=True)
    condition = serializers.IntegerField(required=False, allow_null=True)
    operation_id = serializers.UUIDField(required=False, allow_null=True)
    expected_revision = serializers.IntegerField(required=False, min_value=0, allow_null=True)

class CreateMediaMessageSerializer(serializers.Serializer):
    content = serializers.CharField(required=True)

class CreateMessageSerializer(serializers.Serializer):
    message = serializers.CharField(validators=[required])
    message_type = serializers.CharField(validators=[required], default="text")
    media = CreateMediaMessageSerializer(required=False)

class DistributeContextSerializer(serializers.Serializer):
    lead = serializers.IntegerField(validators=[required])