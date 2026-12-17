from django import forms
from .models import ReflectionPost


class AddAssignment(forms.Form):
    title = forms.CharField(max_length=200)
    description = forms.CharField(widget=forms.Textarea(attrs={'rows': 4}), required=False)


class AddReflection(forms.Form):
    name_post = forms.TypedChoiceField(
        label='When', choices=ReflectionPost.name_choices,
        coerce=lambda v: v in (True, 'True'), widget=forms.RadioSelect)
    title = forms.CharField(max_length=200, required=False,
                            help_text='Optional. Leave blank for "Morning/Evening reflection".')
    content = forms.CharField(label='Reflection', widget=forms.Textarea(attrs={'rows': 6}),
                              required=False)
