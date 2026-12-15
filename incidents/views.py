import logging
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import User
from .forms import EmergencyReportForm, FeedbackForm, IncidentReportForm, PlatformFeedbackForm
from .models import Attachment, Category, Feedback, Incident, Location, PlatformFeedback, StatusLog
from .services import route_and_prioritize_incident

logger = logging.getLogger(__name__)


@login_required
def report_incident(request):
    """Allow any logged-in user to submit a new campus incident (supports ?location=<id> from QR)."""
    initial = {}
    preselected_location = None
    loc_id = request.GET.get('location', '').strip()
    if loc_id.isdigit():
        preselected_location = Location.objects.filter(pk=int(loc_id)).first()
        if preselected_location:
            initial['location'] = preselected_location.pk

    form = IncidentReportForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        incident = form.save(commit=False)
        incident.reporter = request.user
        incident.status = 'submitted'
        route_and_prioritize_incident(incident)
        incident.save()

        uploaded_file = form.cleaned_data.get('attachment')
        if uploaded_file:
            Attachment.objects.create(incident=incident, file=uploaded_file)

        StatusLog.objects.create(
            incident=incident,
            old_status='',
            new_status='submitted',
            changed_by=request.user,
            remark='Incident reported by user.',
        )

        messages.success(request, f'Incident {incident.ticket_id} submitted successfully.')
        return redirect('incidents:incident_detail', pk=incident.pk)

    return render(
        request,
        'incidents/report_incident.html',
        {'form': form, 'preselected_location': preselected_location},
    )


@login_required
def my_complaints(request):
    """List only incidents reported by the currently logged-in user, newest first."""
    incidents = (
        Incident.objects.filter(reporter=request.user)
        .select_related('category', 'location')
        .order_by('-created_at')
    )
    return render(request, 'incidents/my_complaints.html', {'incidents': incidents})


@login_required
def incident_detail(request, pk):
    """Show full incident details and status timeline; other reporters get 404."""
    incident = get_object_or_404(
        Incident.objects.select_related('category', 'location', 'reporter', 'assigned_to'),
        pk=pk,
        reporter=request.user,
    )

    feedback_form = FeedbackForm()
    if request.method == 'POST' and incident.status == 'resolved':
        feedback_form = FeedbackForm(request.POST)
        if feedback_form.is_valid():
            is_reopen = request.POST.get('action') == 'reopen'
            Feedback.objects.create(
                incident=incident,
                rating=int(feedback_form.cleaned_data['rating']),
                comment=feedback_form.cleaned_data['comment'],
                reopened=is_reopen,
            )
            if is_reopen:
                incident.status = 'in_progress'
                incident.resolved_at = None
                incident.save()
                StatusLog.objects.create(
                    incident=incident,
                    old_status='resolved',
                    new_status='in_progress',
                    changed_by=request.user,
                    remark='Reopened by reporter.',
                )
                messages.warning(request, f'{incident.ticket_id} has been reopened.')
            else:
                messages.success(request, 'Thank you for your feedback!')
            return redirect('incidents:incident_detail', pk=incident.pk)

    status_logs = incident.status_logs.select_related('changed_by').order_by('timestamp')
    attachments = incident.attachments.all()
    feedbacks = incident.feedbacks.order_by('-created_at')
    step_order = {
        'submitted': 0,
        'assigned': 1,
        'in_progress': 2,
        'escalated': 2,
        'resolved': 3,
        'closed': 4,
    }
    return render(
        request,
        'incidents/incident_detail.html',
        {
            'incident': incident,
            'status_logs': status_logs,
            'attachments': attachments,
            'feedbacks': feedbacks,
            'feedback_form': feedback_form,
            'current_step': step_order.get(incident.status, 0),
        },
    )


@login_required
def emergency_report(request):
    """Fast-lane emergency report: location + short note, supports ?location=<id> from QR."""
    initial = {}
    preselected_location = None
    loc_id = request.GET.get('location', '').strip()
    if loc_id.isdigit():
        preselected_location = Location.objects.filter(pk=int(loc_id)).first()
        if preselected_location:
            initial['location'] = preselected_location.pk

    form = EmergencyReportForm(request.POST or None, initial=initial)
    if request.method == 'POST' and form.is_valid():
        medical_cat, _ = Category.objects.get_or_create(
            name='Medical Emergency',
            defaults={
                'default_priority': 'critical',
                'department': 'Security',
                'is_sensitive': False,
            },
        )
        incident = Incident(
            reporter=request.user,
            category=medical_cat,
            location=form.cleaned_data['location'],
            description=form.cleaned_data['note'],
            is_emergency=True,
            status='submitted',
        )
        route_and_prioritize_incident(incident)
        incident.priority = 'critical'
        incident.save()

        StatusLog.objects.create(
            incident=incident,
            old_status='',
            new_status='submitted',
            changed_by=request.user,
            remark='Emergency alert triggered via Emergency Lane.',
        )

        logger.warning(
            'EMERGENCY REPORTED: ticket=%s user=%s time=%s location=%s',
            incident.ticket_id,
            request.user.enrollment_no,
            timezone.now().isoformat(),
            incident.location,
        )

        alert_emails = list(
            User.objects.filter(role__in=['security', 'admin'])
            .exclude(email='')
            .values_list('email', flat=True)
        )
        if alert_emails:
            send_mail(
                subject=f'EMERGENCY ALERT: {incident.ticket_id} at {incident.location}',
                message=(
                    f'Emergency reported by {request.user.enrollment_no} at {incident.location}.\n'
                    f'Note: {incident.description}\n'
                    f'Ticket ID: {incident.ticket_id}'
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=alert_emails,
                fail_silently=True,
            )

        messages.success(request, f'Emergency {incident.ticket_id} alerted to Security & Admin!')
        return redirect('incidents:incident_detail', pk=incident.pk)

    return render(
        request,
        'incidents/emergency_report.html',
        {'form': form, 'preselected_location': preselected_location},
    )


@login_required
def student_feedback(request):
    """Allow students/users to submit general platform/safety feedback and see resolved tickets to rate."""
    form = PlatformFeedbackForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        fb = form.save(commit=False)
        fb.user = request.user
        fb.rating = int(form.cleaned_data['rating'])
        fb.save()
        messages.success(request, 'Thank you! Your feedback has been submitted.')
        return redirect('incidents:feedback')

    resolved_unrated = (
        Incident.objects.filter(reporter=request.user, status='resolved', feedbacks__isnull=True)
        .select_related('category', 'location')
        .order_by('-resolved_at', '-created_at')
    )
    my_feedbacks = PlatformFeedback.objects.filter(user=request.user).order_by('-created_at')

    return render(
        request,
        'incidents/feedback.html',
        {
            'form': form,
            'resolved_unrated': resolved_unrated,
            'my_feedbacks': my_feedbacks,
        },
    )
