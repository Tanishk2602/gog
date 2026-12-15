from django.db.models.signals import post_save
from django.dispatch import receiver

from incidents.models import StatusLog
from .services import send_status_email


@receiver(post_save, sender=StatusLog)
def notify_reporter_on_status_log(sender, instance, created, **kwargs):
    """Trigger email notification whenever a new StatusLog entry is created."""
    if created:
        send_status_email(instance.incident, instance.new_status)
