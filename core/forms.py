from django import forms
from django.contrib.auth.forms import UserCreationForm
from .models import User
class SignupForm(UserCreationForm):
    class Meta:
        model=User
        fields=('username','email')
    def clean_username(self):
        name=self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=name).exists():
            raise forms.ValidationError('This username is already taken.')
        return name
