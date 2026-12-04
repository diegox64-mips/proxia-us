from rest_framework import serializers


def required(value):
    if value is None:
        raise serializers.ValidationError('This field is required')


class CreateUserSerializer(serializers.Serializer):
    name = serializers.CharField(validators=[required])
    role = serializers.CharField(validators=[required])
    username = serializers.CharField(validators=[required])
    value = serializers.IntegerField(validators=[required])

class CreateUserTesterSerializer(serializers.Serializer):
    name = serializers.CharField(validators=[required])
    email = serializers.CharField(validators=[required])
    password = serializers.CharField(validators=[required])

class LoginUserSerializer(serializers.Serializer):
    username = serializers.CharField(validators=[required])
    password = serializers.CharField(validators=[required])

class LeadUpdateValidation(serializers.Serializer):
    name = serializers.CharField(validators=[required])
    phone = serializers.CharField(validators=[required])
    email = serializers.CharField(validators=[required])
    condition = serializers.IntegerField(validators=[required])
    interesting = serializers.IntegerField(required=False, allow_null=True)
    comments = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    responsible = serializers.IntegerField(required=False, allow_null=True)
    schedule = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    remove_schedule = serializers.BooleanField(required=False, default=False)
    schedule_id = serializers.IntegerField(required=False, allow_null=True)
    operation_id = serializers.UUIDField(required=False, allow_null=True)
    expected_revision = serializers.IntegerField(required=False, min_value=0, allow_null=True)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)

class PushNotificationCreateValidation(serializers.Serializer):
    device = serializers.CharField(validators=[required])
    token = serializers.CharField(validators=[required])