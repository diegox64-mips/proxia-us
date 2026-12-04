from rest_framework import serializers

def required(value):
    if value is None:
        raise serializers.ValidationError('This field is required')

class CreateLeadValidator(serializers.Serializer):
    name = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    phone = serializers.IntegerField(required=False, allow_null=True)
    email = serializers.CharField(validators=[required])
    source = serializers.CharField(validators=[required])

class CreateCompanyValidator(serializers.Serializer):
    name = serializers.CharField(validators=[required])
    phone = serializers.CharField(validators=[required])
    email = serializers.CharField(validators=[required])
    password = serializers.CharField(validators=[required])
    source = serializers.CharField(validators=[required])