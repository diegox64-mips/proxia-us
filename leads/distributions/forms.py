from django import forms

from distributions.models import CentralRouletteSchedule
from distributions.schedule import WEEKDAY_LABELS, validate_schedule


class CentralRouletteScheduleForm(forms.ModelForm):
    weekdays = forms.MultipleChoiceField(
        label='Dias da semana',
        required=False,
        choices=[(str(i), label) for i, label in enumerate(WEEKDAY_LABELS)],
        widget=forms.CheckboxSelectMultiple,
    )
    expected_version = forms.IntegerField(
        required=False,
        widget=forms.HiddenInput,
    )

    class Meta:
        model = CentralRouletteSchedule
        fields = ('central', 'starts_at', 'ends_at', 'weekdays')
        widgets = {
            'starts_at': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
            'ends_at': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial['expected_version'] = (
            self.instance.version if self.instance.pk else 0
        )
        if self.instance.pk:
            self.fields['central'].disabled = True
            self.initial['weekdays'] = [
                str(day) for day in self.instance.weekdays
            ]

    def clean_weekdays(self):
        return sorted(int(day) for day in self.cleaned_data['weekdays'])

    def clean(self):
        cleaned = super().clean()
        if all(
            name in cleaned
            for name in ('starts_at', 'ends_at', 'weekdays')
        ):
            validate_schedule(
                cleaned['starts_at'], cleaned['ends_at'], cleaned['weekdays'],
            )
        return cleaned
