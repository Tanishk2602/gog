from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import User
from incidents.models import Incident, StatusLog


class Command(BaseCommand):
    help = 'Escalate overdue incidents past due_at and notify admin users.'

    def handle(self, *args, **options):
        now = timezone.now()
        overdue_incidents = Incident.objects.filter(
            due_at__isnull=False,
            due_at__lt=now,
        ).exclude(status__in=['resolved', 'closed', 'escalated'])

        escalated_tickets = []
        for incident in overdue_incidents:
            old_status = incident.status
            incident.status = 'escalated'
            incident.save()

            StatusLog.objects.create(
                incident=incident,
                old_status=old_status,
                new_status='escalated',
                changed_by=None,
                remark='Automatically escalated due to SLA breach.',
            )
            escalated_tickets.append(f"{incident.ticket_id} ({incident.priority})")

        count = len(escalated_tickets)
        if count > 0:
            admin_emails = list(
                User.objects.filter(role='admin')
                .exclude(email='')
                .values_list('email', flat=True)
            )
            if admin_emails:
                send_mail(
                    subject=f'SLA Breach Alert: {count} Incident(s) Escalated',
                    message=(
                        'The following incidents breached their SLA due_at and were escalated:\n\n'
                        + '\n'.join(f'- {t}' for t in escalated_tickets)
                    ),
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=admin_emails,
                    fail_silently=True,
                )

        self.stdout.write(self.style.SUCCESS(f'Escalated {count} overdue incident(s).'))
