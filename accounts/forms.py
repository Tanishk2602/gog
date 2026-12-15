from django import forms


class EnrollmentForm(forms.Form):
    """Step 1 form: user enters enrollment number and password to request a Gmail OTP."""

    enrollment_no = forms.CharField(
        max_length=30,
        label='Enrollment Number',
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. 2023CSE001 or DEMO_ADM1',
            'autofocus': True,
        }),
    )
    password = forms.CharField(
        label='Password',
        widget=forms.PasswordInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter your password',
        }),
    )


class OTPVerifyForm(forms.Form):
    """Step 2 form: user enters the 6-digit OTP sent to their Gmail/college email."""

    otp = forms.CharField(
        max_length=6,
        min_length=6,
        label='6-Digit OTP',
        widget=forms.TextInput(attrs={
            'class': 'form-control text-center fs-4 tracking-widest',
            'placeholder': '000000',
            'maxlength': '6',
            'autofocus': True,
        }),
    )
