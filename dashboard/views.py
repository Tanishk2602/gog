import csv
from datetime import timedelta
import json

import folium
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Q
from django.db.models.functions import TruncDate
from django.http import HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from accounts.models import ROLE_CHOICES
from incidents.forms import AssignIncidentForm, StaffStatusUpdateForm
from incidents.models import AccessLog, Category, Feedback, Incident, Location, PRIORITY_CHOICES, PlatformFeedback, STATUS_CHOICES, StatusLog
from incidents.permissions import ROLE_DEFAULT_DEPARTMENT, can_update, can_view, get_allowed_incidents, get_effective_department, staff_required


def _build_campus_map_html():
    """Build a Folium map with one colored marker per campus Location (no N+1 queries)."""
    locations = list(Location.objects.all())
    coords = [(loc.latitude, loc.longitude) for loc in locations if loc.latitude and loc.longitude]
    if coords:
        center_lat = sum(c[0] for c in coords) / len(coords)
        center_lon = sum(c[1] for c in coords) / len(coords)
    else:
        center_lat, center_lon = 28.5450, 77.1926

    campus_map = folium.Map(location=[center_lat, center_lon], zoom_start=16)
    open_statuses = ['submitted', 'assigned', 'in_progress', 'escalated']

    # Aggregate open incidents by location and category in a single query
    rows = (
        Incident.objects.filter(status__in=open_statuses)
        .values('location_id', 'category__name')
        .annotate(total=Count('id'))
    )
    loc_breakdown = {}
    for row in rows:
        loc_breakdown.setdefault(row['location_id'], []).append((row['category__name'], row['total']))

    for loc in locations:
        if loc.latitude is None or loc.longitude is None:
            continue
        cat_list = loc_breakdown.get(loc.id, [])
        open_count = sum(total for _, total in cat_list)

        if open_count == 0:
            color = 'green'
        elif open_count <= 2:
            color = 'orange'
        else:
            color = 'red'

        lines = [f"<b>{loc}</b><br>Open incidents: {open_count}"]
        for cat_name, total in cat_list:
            lines.append(f"{cat_name}: {total}")
        popup_html = '<br>'.join(lines)

        folium.Marker(
            location=[loc.latitude, loc.longitude],
            popup=folium.Popup(popup_html, max_width=250),
            icon=folium.Icon(color=color),
        ).add_to(campus_map)

    return campus_map._repr_html_()


@login_required
@staff_required
def staff_dashboard(request):
    """Role-filtered incident list with KPI cards, search, and status/priority/category filters."""
    base_incidents = (
        get_allowed_incidents(request.user)
        .select_related('category', 'location', 'reporter', 'assigned_to')
        .order_by('-created_at')
    )

    kpi_counts = base_incidents.aggregate(
        total=Count('id'),
        submitted=Count('id', filter=Q(status='submitted')),
        pending=Count('id', filter=Q(status__in=['submitted', 'assigned'])),
        in_progress=Count('id', filter=Q(status='in_progress')),
        escalated=Count('id', filter=Q(status='escalated')),
        resolved=Count('id', filter=Q(status__in=['resolved', 'closed'])),
    )

    incidents = base_incidents
    status_filter = request.GET.get('status', '').strip()
    priority_filter = request.GET.get('priority', '').strip()
    category_filter = request.GET.get('category', '').strip()
    department_filter = request.GET.get('department', '').strip()
    role_filter = request.GET.get('role', '').strip()
    search_query = request.GET.get('q', '').strip()

    if status_filter:
        incidents = incidents.filter(status=status_filter)
    if priority_filter:
        incidents = incidents.filter(priority=priority_filter)
    if category_filter:
        incidents = incidents.filter(category_id=category_filter)
    if department_filter:
        incidents = incidents.filter(
            Q(department=department_filter) | Q(category__department=department_filter)
        )
    if role_filter:
        if role_filter in ROLE_DEFAULT_DEPARTMENT:
            incidents = incidents.filter(
                Q(assigned_to__role=role_filter)
                | Q(category__department=ROLE_DEFAULT_DEPARTMENT[role_filter])
            )
        elif role_filter == 'security':
            incidents = incidents.filter(Q(assigned_to__role='security') | Q(is_emergency=True))
        elif role_filter == 'committee':
            incidents = incidents.filter(Q(assigned_to__role='committee') | Q(category__is_sensitive=True))
        else:
            incidents = incidents.filter(Q(assigned_to__role=role_filter) | Q(reporter__role=role_filter))
    if search_query:
        incidents = incidents.filter(
            Q(ticket_id__icontains=search_query)
            | Q(description__icontains=search_query)
            | Q(location__building__icontains=search_query)
        )

    emergencies = Incident.objects.none()
    if request.user.is_superuser or request.user.role in ('security', 'admin'):
        emergencies = (
            Incident.objects.filter(is_emergency=True)
            .exclude(status__in=['resolved', 'closed'])
            .exclude(accused=request.user)
            .select_related('category', 'location', 'reporter', 'assigned_to')
            .order_by('-created_at')
        )
        if request.user.role == 'security' and not request.user.is_superuser:
            emergencies = emergencies.filter(category__is_sensitive=False)

    is_admin = request.user.is_superuser or request.user.role == 'admin'
    cat_rows = base_incidents.values('category__name').annotate(total=Count('id')).order_by('-total')
    thirty_days_ago = timezone.now() - timedelta(days=30)
    trend_rows = (
        base_incidents.filter(created_at__gte=thirty_days_ago)
        .annotate(day=TruncDate('created_at'))
        .values('day')
        .annotate(
            total=Count('id'),
            resolved=Count('id', filter=Q(status__in=['resolved', 'closed'])),
        )
        .order_by('day')
    )

    total_kpi = kpi_counts['total'] or 0
    resolution_rate = round((kpi_counts['resolved'] / total_kpi) * 100) if total_kpi else 0
    pct_resolved = round((kpi_counts['resolved'] / total_kpi) * 100) if total_kpi else 0
    pct_pending = round((kpi_counts['pending'] / total_kpi) * 100) if total_kpi else 0
    pct_escalated = round((kpi_counts['escalated'] / total_kpi) * 100) if total_kpi else 0
    pct_in_progress = max(0, 100 - pct_resolved - pct_pending - pct_escalated) if total_kpi else 0

    staff_role_choices = [
        ('faculty', 'Faculty'),
        ('electrician', 'Electrician'),
        ('plumber', 'Plumber'),
        ('cleaner', 'Cleaner'),
        ('maintenance', 'Maintenance'),
        ('security', 'Security'),
    ]
    department_choices = sorted(
        set(Category.objects.values_list('department', flat=True))
        | {'Electrical', 'Housekeeping', 'Maintenance', 'Security', 'CSE', 'ECE', 'Admin'}
    )

    context = {
        'incidents': incidents,
        'emergencies': emergencies,
        'kpi': kpi_counts,
        'resolution_rate': resolution_rate,
        'pct_resolved': pct_resolved,
        'pct_pending': pct_pending,
        'pct_escalated': pct_escalated,
        'pct_in_progress': pct_in_progress,
        'now': timezone.now(),
        'categories': Category.objects.all().order_by('name'),
        'status_choices': STATUS_CHOICES,
        'priority_choices': PRIORITY_CHOICES,
        'status_filter': status_filter,
        'priority_filter': priority_filter,
        'category_filter': category_filter,
        'department_filter': department_filter,
        'role_filter': role_filter,
        'all_role_choices': ROLE_CHOICES,
        'search_query': search_query,
        'map_html': _build_campus_map_html() if is_admin else '',
        'is_admin': is_admin,
        'effective_department': get_effective_department(request.user),
        'staff_role_choices': staff_role_choices,
        'department_choices': department_choices,
        'cat_labels_json': json.dumps([r['category__name'] for r in cat_rows]),
        'cat_counts_json': json.dumps([r['total'] for r in cat_rows]),
        'trend_labels_json': json.dumps([r['day'].strftime('%d %b') for r in trend_rows]),
        'trend_reports_json': json.dumps([r['total'] for r in trend_rows]),
        'trend_resolved_json': json.dumps([r['resolved'] for r in trend_rows]),
    }
    return render(request, 'dashboard/staff_dashboard.html', context)


@login_required
@staff_required
def update_staff_domain(request):
    """Allow non-admin staff/faculty to set their operational role and department."""
    if request.method != 'POST':
        return redirect('dashboard:staff_dashboard')

    allowed_roles = {'faculty', 'electrician', 'plumber', 'cleaner', 'maintenance', 'security'}
    new_role = request.POST.get('role', '').strip()
    new_dept = request.POST.get('department', '').strip()

    if new_role not in allowed_roles:
        return HttpResponseForbidden('Invalid role selection.')

    if not request.user.is_superuser and request.user.role != 'admin':
        request.user.role = new_role
        request.user.department = new_dept or ROLE_DEFAULT_DEPARTMENT.get(new_role, request.user.department)
        request.user.save(update_fields=['role', 'department'])
        messages.success(
            request,
            f'Domain updated to {request.user.get_role_display()} ({request.user.department or "All"}).',
        )
    return redirect('dashboard:staff_dashboard')


@login_required
@staff_required
def claim_emergency(request, pk):
    """Allow security/admin to atomically claim an unclaimed emergency incident."""
    if request.method != 'POST':
        return redirect('dashboard:staff_dashboard')

    if not (request.user.is_superuser or request.user.role in ('security', 'admin')):
        return HttpResponseForbidden('Only security or admin can claim emergencies.')

    with transaction.atomic():
        updated = Incident.objects.filter(
            pk=pk,
            is_emergency=True,
            assigned_to__isnull=True,
        ).update(assigned_to=request.user, status='assigned')

    if updated == 1:
        StatusLog.objects.create(
            incident_id=pk,
            old_status='submitted',
            new_status='assigned',
            changed_by=request.user,
            remark=f'Emergency claimed by {request.user.enrollment_no}.',
        )
        messages.success(request, 'Emergency claimed successfully.')
    else:
        inc = get_object_or_404(Incident.objects.select_related('assigned_to'), pk=pk)
        owner = inc.assigned_to.enrollment_no if inc.assigned_to else 'another responder'
        messages.warning(request, f'This emergency was already claimed by {owner}.')

    return redirect('dashboard:staff_dashboard')


@login_required
@staff_required
def staff_incident_detail(request, pk):
    """Staff detail view with assign (admin), status update, and close (admin) actions."""
    incident = get_object_or_404(
        Incident.objects.select_related('category', 'location', 'reporter', 'assigned_to'),
        pk=pk,
    )

    if not can_view(request.user, incident):
        return HttpResponseForbidden('You do not have permission to view this incident.')

    # Audit log every time a sensitive incident's reporter identity is viewed
    if incident.category.is_sensitive and request.method == 'GET':
        AccessLog.objects.create(
            incident=incident,
            viewed_by=request.user,
            reason='Viewed sensitive incident details and reporter identity.',
        )

    is_admin = request.user.is_superuser or request.user.role == 'admin'
    can_edit = can_update(request.user, incident)

    status_form = StaffStatusUpdateForm(initial={
        'status': incident.status,
        'expected_resolution_date': incident.expected_resolution_date,
        'reassurance_note': incident.reassurance_note,
    })
    assign_form = AssignIncidentForm(initial={'assigned_to': incident.assigned_to})

    if request.method == 'POST':
        if not can_edit:
            return HttpResponseForbidden('This incident is closed or you cannot update it.')

        action = request.POST.get('action')

        if action == 'assign':
            if not is_admin:
                return HttpResponseForbidden('Only admins can assign incidents.')
            assign_form = AssignIncidentForm(request.POST)
            if assign_form.is_valid():
                assignee = assign_form.cleaned_data['assigned_to']
                old_status = incident.status
                incident.assigned_to = assignee
                if assignee and incident.status == 'submitted':
                    incident.status = 'assigned'
                incident.save()
                StatusLog.objects.create(
                    incident=incident,
                    old_status=old_status,
                    new_status=incident.status,
                    changed_by=request.user,
                    remark=f"Assigned to {assignee.enrollment_no}." if assignee else "Unassigned.",
                )
                messages.success(request, 'Assignment updated.')
                return redirect('dashboard:staff_incident_detail', pk=incident.pk)

        elif action == 'update_status':
            status_form = StaffStatusUpdateForm(request.POST)
            if status_form.is_valid():
                old_status = incident.status
                new_status = status_form.cleaned_data['status']
                expected_date = status_form.cleaned_data.get('expected_resolution_date')
                reassurance = status_form.cleaned_data.get('reassurance_note', '').strip()
                remark = status_form.cleaned_data['remark'].strip()

                incident.status = new_status
                incident.expected_resolution_date = expected_date
                incident.reassurance_note = reassurance
                if new_status == 'resolved' and not incident.resolved_at:
                    incident.resolved_at = timezone.now()
                incident.save()

                log_remark = remark or f"Status updated to {new_status}."
                if reassurance:
                    log_remark = f"{log_remark} | Reassurance: {reassurance}"
                if expected_date:
                    log_remark = f"{log_remark} (Expected by {expected_date.strftime('%d %b %Y')})"

                StatusLog.objects.create(
                    incident=incident,
                    old_status=old_status,
                    new_status=new_status,
                    changed_by=request.user,
                    remark=log_remark,
                )
                messages.success(request, 'Incident status and student reassurance updated.')
                return redirect('dashboard:staff_incident_detail', pk=incident.pk)

        elif action == 'close':
            if not is_admin:
                return HttpResponseForbidden('Only admins can close incidents.')
            old_status = incident.status
            incident.status = 'closed'
            if not incident.resolved_at:
                incident.resolved_at = timezone.now()
            incident.save()
            StatusLog.objects.create(
                incident=incident,
                old_status=old_status,
                new_status='closed',
                changed_by=request.user,
                remark='Incident closed by admin.',
            )
            messages.success(request, 'Incident closed.')
            return redirect('dashboard:staff_incident_detail', pk=incident.pk)

    context = {
        'incident': incident,
        'status_logs': incident.status_logs.select_related('changed_by').order_by('timestamp'),
        'attachments': incident.attachments.all(),
        'status_form': status_form,
        'assign_form': assign_form,
        'is_admin': is_admin,
        'can_edit': can_edit,
    }
    return render(request, 'dashboard/staff_incident_detail.html', context)


@login_required
@staff_required
def access_log_list(request):
    """Read-only admin page listing AccessLog entries with filters."""
    if not (request.user.is_superuser or request.user.role == 'admin'):
        return HttpResponseForbidden('Only admins can view access logs.')

    logs = AccessLog.objects.select_related('incident', 'viewed_by').order_by('-viewed_at')
    ticket_filter = request.GET.get('ticket_id', '').strip()
    viewer_filter = request.GET.get('viewed_by', '').strip()

    if ticket_filter:
        logs = logs.filter(incident__ticket_id__icontains=ticket_filter)
    if viewer_filter:
        logs = logs.filter(viewed_by__enrollment_no__icontains=viewer_filter)

    return render(
        request,
        'dashboard/access_logs.html',
        {
            'logs': logs,
            'ticket_filter': ticket_filter,
            'viewer_filter': viewer_filter,
        },
    )


@login_required
@staff_required
def campus_map_view(request):
    """Dedicated campus map page using Folium."""
    if not (request.user.is_superuser or request.user.role == 'admin'):
        return HttpResponseForbidden('Only admins can view the campus map.')
    return render(request, 'dashboard/campus_map.html', {'map_html': _build_campus_map_html()})


@login_required
@staff_required
def analytics_view(request):
    """Detailed admin analytics dashboard with department, SLA, status, priority, and feedback insights."""
    if not (request.user.is_superuser or request.user.role == 'admin'):
        return HttpResponseForbidden('Only admins can view analytics.')

    now = timezone.now()
    total_incidents = Incident.objects.count()
    resolved_count = Incident.objects.filter(status__in=['resolved', 'closed']).count()
    open_count = Incident.objects.exclude(status__in=['resolved', 'closed']).count()
    escalated_count = Incident.objects.filter(status='escalated').count()
    overdue_count = Incident.objects.filter(due_at__isnull=False, due_at__lt=now).exclude(
        status__in=['resolved', 'closed']
    ).count()
    emergency_count = Incident.objects.filter(is_emergency=True).count()
    resolution_rate = round((resolved_count / total_incidents) * 100, 1) if total_incidents else 0

    by_category = Category.objects.annotate(count=Count('incidents')).order_by('-count')
    top_locations = Location.objects.annotate(count=Count('incidents')).order_by('-count')[:5]

    avg_duration = (
        Incident.objects.filter(resolved_at__isnull=False)
        .annotate(duration=ExpressionWrapper(F('resolved_at') - F('created_at'), output_field=DurationField()))
        .aggregate(avg=Avg('duration'))['avg']
    )
    avg_resolve_hours = round(avg_duration.total_seconds() / 3600, 2) if avg_duration else 0

    # Department breakdown
    dept_rows = (
        Incident.objects.values('category__department')
        .annotate(
            total=Count('id'),
            open_cnt=Count('id', filter=~Q(status__in=['resolved', 'closed'])),
            escalated_cnt=Count('id', filter=Q(status='escalated')),
            resolved_cnt=Count('id', filter=Q(status__in=['resolved', 'closed'])),
        )
        .order_by('-total')
    )
    departments = []
    for row in dept_rows:
        tot = row['total'] or 1
        departments.append({
            'name': row['category__department'] or 'Unassigned',
            'total': row['total'],
            'open': row['open_cnt'],
            'escalated': row['escalated_cnt'],
            'resolved': row['resolved_cnt'],
            'rate': round((row['resolved_cnt'] / tot) * 100),
        })

    # Status & Priority breakdown for charts
    status_map = dict(STATUS_CHOICES)
    status_rows = Incident.objects.values('status').annotate(count=Count('id'))
    status_labels = [status_map.get(r['status'], r['status']) for r in status_rows]
    status_counts = [r['count'] for r in status_rows]

    priority_map = dict(PRIORITY_CHOICES)
    priority_rows = Incident.objects.values('priority').annotate(count=Count('id'))
    priority_labels = [priority_map.get(r['priority'], r['priority']) for r in priority_rows]
    priority_counts = [r['count'] for r in priority_rows]

    # Student feedback summary
    avg_ticket_rating = Feedback.objects.aggregate(avg=Avg('rating'))['avg']
    avg_platform_rating = PlatformFeedback.objects.aggregate(avg=Avg('rating'))['avg']
    recent_platform_feedbacks = PlatformFeedback.objects.select_related('user').order_by('-created_at')[:4]

    thirty_days_ago = now - timedelta(days=30)
    daily_qs = (
        Incident.objects.filter(created_at__gte=thirty_days_ago)
        .annotate(day=TruncDate('created_at'))
        .values('day')
        .annotate(count=Count('id'))
        .order_by('day')
    )

    context = {
        'total_incidents': total_incidents,
        'resolved_count': resolved_count,
        'open_count': open_count,
        'escalated_count': escalated_count,
        'overdue_count': overdue_count,
        'emergency_count': emergency_count,
        'resolution_rate': resolution_rate,
        'avg_resolve_hours': avg_resolve_hours,
        'by_category': by_category,
        'top_locations': top_locations,
        'departments': departments,
        'avg_ticket_rating': round(avg_ticket_rating, 1) if avg_ticket_rating else '-',
        'avg_platform_rating': round(avg_platform_rating, 1) if avg_platform_rating else '-',
        'recent_platform_feedbacks': recent_platform_feedbacks,
        'category_labels_json': json.dumps([c.name for c in by_category]),
        'category_counts_json': json.dumps([c.count for c in by_category]),
        'status_labels_json': json.dumps(status_labels),
        'status_counts_json': json.dumps(status_counts),
        'priority_labels_json': json.dumps(priority_labels),
        'priority_counts_json': json.dumps(priority_counts),
        'daily_labels_json': json.dumps([d['day'].strftime('%Y-%m-%d') for d in daily_qs]),
        'daily_counts_json': json.dumps([d['count'] for d in daily_qs]),
    }
    return render(request, 'dashboard/analytics.html', context)


@login_required
@staff_required
def export_analytics_csv(request):
    """Export anonymized incident counts and timings (no personal names)."""
    if not (request.user.is_superuser or request.user.role == 'admin'):
        return HttpResponseForbidden('Only admins can export analytics.')

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="campus_incidents_analytics.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'Ticket ID', 'Category', 'Department', 'Priority',
        'Status', 'Is Emergency', 'Created At', 'Resolved At', 'Resolution Hours',
    ])

    for inc in Incident.objects.select_related('category').order_by('-created_at'):
        res_hours = ''
        if inc.resolved_at:
            res_hours = round((inc.resolved_at - inc.created_at).total_seconds() / 3600, 2)
        writer.writerow([
            inc.ticket_id,
            inc.category.name,
            inc.department or inc.category.department,
            inc.priority,
            inc.status,
            inc.is_emergency,
            inc.created_at.strftime('%Y-%m-%d %H:%M'),
            inc.resolved_at.strftime('%Y-%m-%d %H:%M') if inc.resolved_at else '',
            res_hours,
        ])

    return response


@login_required
@staff_required
def room_qr_codes(request):
    """Printable QR code posters for every campus room/lab."""
    locations = Location.objects.all().order_by('building', 'floor', 'room')
    return render(request, 'dashboard/room_qr_codes.html', {'locations': locations})
