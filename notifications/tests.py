from django.core import mail
from django.test import TestCase

from accounts.models import User
from incidents.models import Category, Incident, Location, StatusLog


class StatusNotificationTests(TestCase):
    def setUp(self):
        self.reporter = User.objects.create_user(
            enrollment_no='2023CSE050',
            email='reporter@college.edu',
            first_name='Ananya Rao',
            role='student',
        )
        self.normal_cat = Category.objects.create(
            name='Electrical Fault', default_priority='high', department='Electrical', is_sensitive=False
        )
        self.sensitive_cat = Category.objects.create(
            name='Harassment/Safety', default_priority='high', department='Committee', is_sensitive=True
        )
        self.location = Location.objects.create(building='Library', floor='1st', room='Hall')

    def test_normal_status_log_sends_email_with_details(self):
        inc = Incident.objects.create(
            reporter=self.reporter,
            category=self.normal_cat,
            location=self.location,
            description='Light out in reading hall.',
        )
        mail.outbox.clear()
        StatusLog.objects.create(
            incident=inc, old_status='submitted', new_status='in_progress', changed_by=self.reporter
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(inc.ticket_id, mail.outbox[0].body)
        self.assertIn('in_progress', mail.outbox[0].body)
        self.assertIn('Ananya Rao', mail.outbox[0].body)

    def test_sensitive_status_log_omits_description_and_names(self):
        inc = Incident.objects.create(
            reporter=self.reporter,
            category=self.sensitive_cat,
            location=self.location,
            description='Confidential harassment incident details.',
        )
        mail.outbox.clear()
        StatusLog.objects.create(
            incident=inc, old_status='submitted', new_status='assigned', changed_by=self.reporter
        )
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn(inc.ticket_id, body)
        self.assertIn('assigned', body)
        self.assertNotIn('Confidential harassment', body)
        self.assertNotIn('Ananya Rao', body)
        self.assertNotIn('2023CSE050', body)
