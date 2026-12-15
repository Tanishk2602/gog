import os
from django import forms
from accounts.models import User
from .models import Feedback, Incident, Location, PlatformFeedback, STATUS_CHOICES

ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.pdf'}
MAX_UPLOAD_SIZE = 5 * 1024 * 1024  # 5 MB


class IncidentReportForm(forms.ModelForm):
    """Form for reporters to submit a campus incident with an optional attachment."""

    attachment = forms.FileField(
        required=False,
        label='Photo / PDF Evidence (optional, max 5 MB)',
        widget=forms.ClearableFileInput(attrs={'class': 'form-control'}),
    )

    class Meta:
        model = Incident
        fields = ['category', 'location', 'description', 'accused', 'is_emergency']
        widgets = {
            'category': forms.Select(attrs={'class': 'form-select'}),
            'location': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Describe what happened and any helpful details...',
            }),
            'accused': forms.Select(attrs={'class': 'form-select'}),
            'is_emergency': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_attachment(self):
        uploaded = self.cleaned_data.get('attachment')
        if not uploaded:
            return uploaded

        ext = os.path.splitext(uploaded.name)[1].lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise forms.ValidationError('Only JPG, PNG, or PDF files are allowed.')

        if uploaded.size > MAX_UPLOAD_SIZE:
            raise forms.ValidationError('File size must be 5 MB or less.')

        return uploaded


class StaffStatusUpdateForm(forms.Form):
    """Form for staff to update an incident's status, remark, and student reassurance timeline."""

    status = forms.ChoiceField(
        choices=[choice for choice in STATUS_CHOICES if choice[0] != 'closed'],
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    expected_resolution_date = forms.DateField(
        required=False,
        label='Expected Resolution Date',
        widget=forms.DateInput(attrs={'type': 'date', 'class': 'form-control'}),
    )
    reassurance_note = forms.CharField(
        required=False,
        max_length=255,
        label='Reassurance Message for Student',
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Accepted — will be resolved tomorrow / may take 2-3 days',
        }),
    )
    remark = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'Add an update remark...',
        }),
    )


class AssignIncidentForm(forms.Form):
    """Admin-only form to assign an incident to a staff member."""

    assigned_to = forms.ModelChoiceField(
        queryset=User.objects.filter(
            role__in=['faculty', 'electrician', 'plumber', 'cleaner', 'maintenance', 'security', 'committee', 'admin']
        ).order_by('enrollment_no'),
        required=False,
        empty_label='-- Unassigned --',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )


class EmergencyReportForm(forms.Form):
    """Short emergency form: location and brief note only."""

    location = forms.ModelChoiceField(
        queryset=Location.objects.all().order_by('building', 'floor', 'room'),
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    note = forms.CharField(
        max_length=500,
        label='Short Note',
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'Briefly describe the emergency...',
        }),
    )


class FeedbackForm(forms.ModelForm):
    """Reporter feedback form shown only when an incident is resolved."""

    RATING_CHOICES = [(i, f'{i} / 5') for i in range(1, 6)]
    rating = forms.ChoiceField(
        choices=RATING_CHOICES,
        initial=5,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = Feedback
        fields = ['rating', 'comment']
        widgets = {
            'comment': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 2,
                'placeholder': 'Share feedback or explain why you are reopening...',
            }),
        }


class PlatformFeedbackForm(forms.ModelForm):
    """General feedback form for students to rate Campus Connect and share suggestions."""

    RATING_CHOICES = [(i, f'{i} Star{"s" if i > 1 else ""}') for i in range(5, 0, -1)]
    rating = forms.ChoiceField(
        choices=RATING_CHOICES,
        initial=5,
        widget=forms.Select(attrs={'class': 'form-select'}),
    )

    class Meta:
        model = PlatformFeedback
        fields = ['category', 'rating', 'message']
        widgets = {
            'category': forms.Select(attrs={'class': 'form-select'}),
            'message': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Share your suggestions, experience, or safety ideas...',
            }),
        }
