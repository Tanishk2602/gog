from django.conf import settings
from django.core.mail import send_mail


def send_status_email(incident, new_status):
    """Email the reporter when an incident status changes; redact sensitive cases."""
    recipient = incident.reporter.email
    if not recipient:
        return

    if incident.category.is_sensitive:
        subject = f"Update on Ticket {incident.ticket_id}"
        message = (
            f"Ticket ID: {incident.ticket_id}\n"
            f"New Status: {new_status}\n"
        )
    else:
        reporter_name = incident.reporter.first_name or incident.reporter.enrollment_no
        subject = f"[{incident.ticket_id}] Status Updated: {new_status}"
        message = (
            f"Hello {reporter_name},\n\n"
            f"Your incident ({incident.ticket_id}) has been updated.\n"
            f"Category: {incident.category.name}\n"
            f"Location: {incident.location}\n"
            f"New Status: {new_status}\n"
        )

    send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient],
        fail_silently=True,
    )
