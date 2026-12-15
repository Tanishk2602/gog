from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from datetime import timedelta

from accounts.models import User
from .models import Category, Feedback, Incident, Location, PlatformFeedback, StatusLog
from .services import route_and_prioritize_incident


class IncidentModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            enrollment_no='2023CSE001',
            email='student@college.edu',
            role='student',
        )
        self.category = Category.objects.create(
            name='Electrical Fault',
            default_priority='high',
            department='Electrical',
        )
        self.location = Location.objects.create(
            building='Academic Block A',
            floor='1st Floor',
            room='101',
        )

    def test_ticket_id_auto_generated_sequentially(self):
        today_str = timezone.localdate().strftime('%Y%m%d')
        inc1 = Incident.objects.create(
            reporter=self.user,
            category=self.category,
            location=self.location,
            description='Light flickering',
        )
        inc2 = Incident.objects.create(
            reporter=self.user,
            category=self.category,
            location=self.location,
            description='Fan not working',
        )
        self.assertEqual(inc1.ticket_id, f'CMP-{today_str}-0001')
        self.assertEqual(inc2.ticket_id, f'CMP-{today_str}-0002')


class ReporterScreensTests(TestCase):
    def setUp(self):
        self.user1 = User.objects.create_user(
            enrollment_no='2023CSE001',
            email='u1@college.edu',
            role='student',
        )
        self.user2 = User.objects.create_user(
            enrollment_no='2023CSE002',
            email='u2@college.edu',
            role='student',
        )
        self.category = Category.objects.create(
            name='Electrical Fault',
            default_priority='high',
            department='Electrical',
        )
        self.location = Location.objects.create(
            building='Academic Block A',
            floor='1st Floor',
            room='101',
        )

    def test_reporter_can_submit_and_view_own_incident(self):
        self.client.force_login(self.user1)
        resp = self.client.post(
            reverse('incidents:report'),
            {
                'category': self.category.pk,
                'location': self.location.pk,
                'description': 'Broken corridor light.',
                'is_emergency': False,
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        inc = Incident.objects.get(reporter=self.user1)
        self.assertEqual(inc.status, 'submitted')
        self.assertEqual(inc.priority, 'high')
        self.assertEqual(StatusLog.objects.filter(incident=inc, new_status='submitted').count(), 1)

    def test_invalid_file_type_rejected(self):
        self.client.force_login(self.user1)
        bad_file = SimpleUploadedFile('malware.exe', b'badbytes', content_type='application/octet-stream')
        resp = self.client.post(
            reverse('incidents:report'),
            {
                'category': self.category.pk,
                'location': self.location.pk,
                'description': 'Broken light.',
                'attachment': bad_file,
            },
        )
        self.assertContains(resp, 'Only JPG, PNG, or PDF files are allowed.')
        self.assertEqual(Incident.objects.count(), 0)

    def test_users_cannot_see_each_others_incidents(self):
        inc1 = Incident.objects.create(
            reporter=self.user1,
            category=self.category,
            location=self.location,
            description='User 1 private issue',
        )
        self.client.force_login(self.user2)
        list_resp = self.client.get(reverse('incidents:my_complaints'))
        self.assertNotContains(list_resp, inc1.ticket_id)

        detail_resp = self.client.get(reverse('incidents:incident_detail', args=[inc1.pk]))
        self.assertEqual(detail_resp.status_code, 404)


class AutoRoutingAndSLATests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            enrollment_no='2023CSE010', email='s10@college.edu', role='student'
        )
        self.cat_low = Category.objects.create(
            name='Cleanliness', default_priority='low', department='Housekeeping'
        )
        self.cat_high = Category.objects.create(
            name='Electrical Fault', default_priority='high', department='Electrical'
        )
        self.location = Location.objects.create(building='Block B', floor='2nd', room='202')

    def test_low_priority_defaults_to_7_day_sla(self):
        inc = Incident(
            reporter=self.user,
            category=self.cat_low,
            location=self.location,
            description='Dusty classroom floor.',
        )
        route_and_prioritize_incident(inc)
        self.assertEqual(inc.department, 'Housekeeping')
        self.assertEqual(inc.priority, 'low')
        delta = inc.due_at - timezone.now()
        self.assertAlmostEqual(delta.total_seconds(), timedelta(days=7).total_seconds(), delta=5)

    def test_safety_keyword_and_emergency_bump_priority(self):
        # high (2) + keyword (+1) = critical (3), SLA = 2 minutes
        inc = Incident(
            reporter=self.user,
            category=self.cat_high,
            location=self.location,
            description='Smoke and fire near electrical panel!',
            is_emergency=False,
        )
        route_and_prioritize_incident(inc)
        self.assertEqual(inc.department, 'Electrical')
        self.assertEqual(inc.priority, 'critical')
        delta = inc.due_at - timezone.now()
        self.assertAlmostEqual(delta.total_seconds(), timedelta(minutes=2).total_seconds(), delta=5)

    def test_low_with_emergency_and_keyword_becomes_high(self):
        # low (0) + emergency (+1) + keyword (+1) = high (2), SLA = 24 hours
        inc = Incident(
            reporter=self.user,
            category=self.cat_low,
            location=self.location,
            description='Student stuck in restroom with broken lock.',
            is_emergency=True,
        )
        route_and_prioritize_incident(inc)
        self.assertEqual(inc.priority, 'high')
        delta = inc.due_at - timezone.now()
        self.assertAlmostEqual(delta.total_seconds(), timedelta(hours=24).total_seconds(), delta=5)


class EmergencyLaneTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.security = User.objects.create_user(enrollment_no='SEC01', email='sec@c.edu', role='security')
        self.admin = User.objects.create_user(enrollment_no='ADM01', email='adm@c.edu', role='admin')
        self.location = Location.objects.create(building='Sports Complex', floor='Ground', room='Court')

    def test_emergency_report_creates_critical_incident_and_emails_security_and_admin(self):
        self.client.force_login(self.student)
        mail.outbox.clear()
        resp = self.client.post(
            reverse('incidents:emergency_report'),
            {'location': self.location.pk, 'note': 'Student fainted near court.'},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        inc = Incident.objects.get(reporter=self.student)
        self.assertTrue(inc.is_emergency)
        self.assertEqual(inc.priority, 'critical')
        self.assertEqual(inc.category.name, 'Medical Emergency')
        # 1st email: StatusLog notification to reporter; 2nd email: emergency alert to security & admin
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[0].to, ['s@c.edu'])
        self.assertCountEqual(mail.outbox[1].to, ['sec@c.edu', 'adm@c.edu'])


class FeedbackAndReopenTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.cat = Category.objects.create(name='Cleanliness', default_priority='low', department='Housekeeping')
        self.loc = Location.objects.create(building='Library', floor='1st', room='Hall')
        self.inc = Incident.objects.create(
            reporter=self.student, category=self.cat, location=self.loc, description='Spill', status='resolved'
        )

    def test_reporter_can_reopen_resolved_incident_with_feedback(self):
        self.client.force_login(self.student)
        resp = self.client.post(
            reverse('incidents:incident_detail', args=[self.inc.pk]),
            {'rating': '2', 'comment': 'Still dirty', 'action': 'reopen'},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.inc.refresh_from_db()
        self.assertEqual(self.inc.status, 'in_progress')
        self.assertTrue(Feedback.objects.filter(incident=self.inc, rating=2, reopened=True).exists())
        self.assertTrue(StatusLog.objects.filter(incident=self.inc, new_status='in_progress').exists())


class QRLocationAutoFillTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.lab = Location.objects.create(building='Academic Block A', floor='2nd Floor', room='CSE Lab 2')

    def test_qr_location_param_preselects_location_in_report_and_emergency(self):
        self.client.force_login(self.student)

        report_resp = self.client.get(reverse('incidents:report') + f'?location={self.lab.pk}')
        self.assertEqual(report_resp.status_code, 200)
        self.assertContains(report_resp, 'QR Location Locked:')
        self.assertContains(report_resp, 'CSE Lab 2')
        self.assertEqual(report_resp.context['form'].initial.get('location'), self.lab.pk)

        emerg_resp = self.client.get(reverse('incidents:emergency_report') + f'?location={self.lab.pk}')
        self.assertEqual(emerg_resp.status_code, 200)
        self.assertContains(emerg_resp, 'QR Location Locked:')
        self.assertEqual(emerg_resp.context['form'].initial.get('location'), self.lab.pk)


class StudentPlatformFeedbackTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')

    def test_student_can_submit_general_feedback(self):
        self.client.force_login(self.student)
        resp = self.client.post(
            reverse('incidents:feedback'),
            {'category': 'safety', 'rating': '5', 'message': 'QR code reporting is super fast!'},
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(
            PlatformFeedback.objects.filter(user=self.student, rating=5, category='safety').exists()
        )
