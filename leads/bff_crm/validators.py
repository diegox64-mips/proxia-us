from rest_framework import serializers


def required(value):
    if value is None:
        raise serializers.ValidationError('This field is required')


class GetProposalValidator(serializers.Serializer):
    id = serializers.UUIDField(validators=[required])

class GetContractValidator(serializers.Serializer):
    id = serializers.UUIDField(validators=[required])