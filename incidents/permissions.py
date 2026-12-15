from functools import wraps
from django.db.models import Q
from django.http import HttpResponseForbidden
from .models import Incident

STAFF_ROLES = {
    'admin', 'faculty', 'electrician', 'plumber', 'cleaner', 'maintenance', 'security', 'committee'
}

DOMAIN_ROLES = {'faculty', 'electrician', 'plumber', 'cleaner', 'maintenance'}

ROLE_DEFAULT_DEPARTMENT = {
    'electrician': 'Electrical',
    'cleaner': 'Housekeeping',
    'plumber': 'Maintenance',
    'maintenance': 'Maintenance',
}


def get_effective_department(user):
    """Return the user's explicit department or default domain department for their role."""
    return user.department or ROLE_DEFAULT_DEPARTMENT.get(user.role, '')


def _is_sensitive_handler(user):
    """Return True if user is allowed to handle sensitive incidents."""
    return (
        user.is_superuser
        or user.role in ('admin', 'committee')
        or (user.role == 'faculty' and user.is_designated_faculty)
    )


def get_allowed_incidents(user):
    """Return the Incident queryset a user is allowed to view on the dashboard."""
    if not user.is_authenticated:
        return Incident.objects.none()

    # Conflict rule: never show incidents where the viewer is named as accused
    base_qs = Incident.objects.exclude(accused=user)

    if user.is_superuser or user.role == 'admin':
        return base_qs
    if user.role == 'committee':
        return base_qs.filter(category__is_sensitive=True)
    if user.role in DOMAIN_ROLES:
        dept = get_effective_department(user)
        if user.role == 'faculty' and user.is_designated_faculty:
            return base_qs.filter(Q(category__department=dept) | Q(category__is_sensitive=True))
        return base_qs.filter(category__department=dept, category__is_sensitive=False)
    if user.role == 'security':
        return base_qs.filter(is_emergency=True, category__is_sensitive=False)
    return base_qs.filter(reporter=user)


def can_view(user, incident):
    """Return True if user has permission to view this incident."""
    if not user.is_authenticated:
        return False

    if incident.accused_id == user.id:
        return False

    if incident.category.is_sensitive:
        return incident.reporter_id == user.id or _is_sensitive_handler(user)

    if user.is_superuser or user.role == 'admin':
        return True
    if incident.reporter_id == user.id:
        return True
    if user.role in DOMAIN_ROLES and incident.category.department == get_effective_department(user):
        return True
    if user.role == 'security' and incident.is_emergency:
        return True
    return False


def can_update(user, incident):
    """Return True if user can update this incident (closed incidents are read-only)."""
    if not user.is_authenticated or incident.status == 'closed':
        return False
    if incident.accused_id == user.id:
        return False
    if incident.category.is_sensitive:
        return _is_sensitive_handler(user)

    if user.is_superuser or user.role == 'admin':
        return True
    if user.role in DOMAIN_ROLES and incident.category.department == get_effective_department(user):
        return True
    if user.role == 'security' and incident.is_emergency:
        return True
    return False


def staff_required(view_func):
    """Decorator restricting access to staff roles."""
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return HttpResponseForbidden('Authentication required.')
        if not (request.user.is_superuser or request.user.role in STAFF_ROLES):
            return HttpResponseForbidden('You do not have permission to access the staff dashboard.')
        return view_func(request, *args, **kwargs)
    return _wrapped
