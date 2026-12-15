from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

PRIORITY_CHOICES = [
    ('low', 'Low'),
    ('medium', 'Medium'),
    ('high', 'High'),
    ('critical', 'Critical'),
]

STATUS_CHOICES = [
    ('submitted', 'Submitted'),
    ('assigned', 'Assigned'),
    ('in_progress', 'In Progress'),
    ('resolved', 'Resolved'),
    ('closed', 'Closed'),
    ('escalated', 'Escalated'),
]


class Category(models.Model):
    """Incident category with default priority, routing department, and sensitivity flag."""

    name = models.CharField(max_length=100, unique=True)
    default_priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='medium')
    department = models.CharField(max_length=100)
    is_sensitive = models.BooleanField(default=False)

    class Meta:
        verbose_name_plural = 'Categories'

    def __str__(self):
        return self.name


class Location(models.Model):
    """Campus location with building, floor, room, and map coordinates."""

    building = models.CharField(max_length=100)
    floor = models.CharField(max_length=50, blank=True)
    room = models.CharField(max_length=50, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)

    def __str__(self):
        parts = [self.building]
        if self.floor:
            parts.append(self.floor)
        if self.room:
            parts.append(self.room)
        return ' - '.join(parts)


class Incident(models.Model):
    """Main campus incident report with auto-generated daily ticket ID."""

    ticket_id = models.CharField(max_length=30, unique=True, blank=True)
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reported_incidents',
    )
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='incidents')
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='incidents')
    department = models.CharField(max_length=100, blank=True)
    description = models.TextField()
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='medium')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='submitted')
    is_emergency = models.BooleanField(default=False)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_incidents',
    )
    accused = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='accused_in_incidents',
    )
    due_at = models.DateTimeField(null=True, blank=True)
    expected_resolution_date = models.DateField(null=True, blank=True)
    reassurance_note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    def save(self, *args, **kwargs):
        if not self.ticket_id:
            today_str = timezone.localdate().strftime('%Y%m%d')
            prefix = f"CMP-{today_str}-"
            last_incident = (
                Incident.objects.filter(ticket_id__startswith=prefix)
                .order_by('-ticket_id')
                .first()
            )
            if last_incident:
                last_num = int(last_incident.ticket_id.split('-')[-1])
                next_num = last_num + 1
            else:
                next_num = 1
            self.ticket_id = f"{prefix}{next_num:04d}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ticket_id} ({self.category.name})"


class Attachment(models.Model):
    """Uploaded photo or PDF evidence attached to an incident."""

    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name='attachments')
    file = models.FileField(upload_to='incident_attachments/')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Attachment for {self.incident.ticket_id}"


class StatusLog(models.Model):
    """Audit trail of every status change on an incident."""

    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name='status_logs')
    old_status = models.CharField(max_length=20, blank=True)
    new_status = models.CharField(max_length=20)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    remark = models.TextField(blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.incident.ticket_id}: {self.old_status} -> {self.new_status}"


class Feedback(models.Model):
    """Reporter rating and optional reopen request after resolution."""

    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name='feedbacks')
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True)
    reopened = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Feedback {self.rating}/5 for {self.incident.ticket_id}"


class AccessLog(models.Model):
    """Audit log recording every time a sensitive incident's identity is viewed."""

    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name='access_logs')
    viewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    viewed_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=255, blank=True)

    def __str__(self):
        return f"{self.incident.ticket_id} viewed by {self.viewed_by}"


class PlatformFeedback(models.Model):
    """General student/user feedback on Campus Connect and campus safety."""

    FEEDBACK_CATEGORIES = [
        ('safety', 'Campus Safety Suggestion'),
        ('response', 'Response & Resolution Speed'),
        ('ui', 'Portal / App Experience'),
        ('other', 'Other'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='platform_feedbacks',
    )
    category = models.CharField(max_length=30, choices=FEEDBACK_CATEGORIES, default='safety')
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Feedback ({self.rating}/5) by {self.user.enrollment_no}"
