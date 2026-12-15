from datetime import timedelta
from io import StringIO

from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from incidents.models import AccessLog, Category, Incident, Location, StatusLog


class StaffDashboardPermissionTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.faculty_elec = User.objects.create_user(
            enrollment_no='FAC_EL', email='fe@c.edu', role='faculty', department='Electrical'
        )
        self.faculty_maint = User.objects.create_user(
            enrollment_no='FAC_MN', email='fm@c.edu', role='faculty', department='Maintenance'
        )
        self.security = User.objects.create_user(
            enrollment_no='SEC01', email='sec@c.edu', role='security', department='Security'
        )
        self.admin = User.objects.create_user(
            enrollment_no='ADM01', email='adm@c.edu', role='admin', department='Admin'
        )

        self.cat_elec = Category.objects.create(name='Electrical Fault', default_priority='high', department='Electrical')
        self.cat_maint = Category.objects.create(name='Damaged Infra', default_priority='medium', department='Maintenance')
        self.location = Location.objects.create(building='Block A', floor='1st', room='101')

        self.inc_elec = Incident.objects.create(
            reporter=self.student, category=self.cat_elec, location=self.location, description='Spark in switch'
        )
        self.inc_emerg = Incident.objects.create(
            reporter=self.student, category=self.cat_maint, location=self.location,
            description='Ceiling collapsed', is_emergency=True,
        )

    def test_student_cannot_access_staff_dashboard(self):
        self.client.force_login(self.student)
        resp = self.client.get(reverse('dashboard:staff_dashboard'))
        self.assertEqual(resp.status_code, 403)

    def test_faculty_sees_only_their_department(self):
        self.client.force_login(self.faculty_elec)
        resp = self.client.get(reverse('dashboard:staff_dashboard'))
        self.assertContains(resp, self.inc_elec.ticket_id)
        self.assertNotContains(resp, self.inc_emerg.ticket_id)

        # Cannot open incident from another department
        detail_resp = self.client.get(reverse('dashboard:staff_incident_detail', args=[self.inc_emerg.pk]))
        self.assertEqual(detail_resp.status_code, 403)

    def test_security_sees_only_emergencies(self):
        self.client.force_login(self.security)
        resp = self.client.get(reverse('dashboard:staff_dashboard'))
        self.assertContains(resp, self.inc_emerg.ticket_id)
        self.assertNotContains(resp, self.inc_elec.ticket_id)

    def test_only_admin_can_assign_and_close_and_closed_is_readonly(self):
        # Faculty cannot close
        self.client.force_login(self.faculty_elec)
        resp = self.client.post(
            reverse('dashboard:staff_incident_detail', args=[self.inc_elec.pk]),
            {'action': 'close'},
        )
        self.assertEqual(resp.status_code, 403)

        # Admin can assign, update status, and close
        self.client.force_login(self.admin)
        self.client.post(
            reverse('dashboard:staff_incident_detail', args=[self.inc_elec.pk]),
            {'action': 'assign', 'assigned_to': self.faculty_elec.pk},
        )
        self.inc_elec.refresh_from_db()
        self.assertEqual(self.inc_elec.assigned_to, self.faculty_elec)
        self.assertEqual(self.inc_elec.status, 'assigned')

        self.client.post(
            reverse('dashboard:staff_incident_detail', args=[self.inc_elec.pk]),
            {'action': 'close'},
        )
        self.inc_elec.refresh_from_db()
        self.assertEqual(self.inc_elec.status, 'closed')
        self.assertTrue(StatusLog.objects.filter(incident=self.inc_elec, new_status='closed').exists())

        # Closed incident becomes read-only even for admin
        resp_after_close = self.client.post(
            reverse('dashboard:staff_incident_detail', args=[self.inc_elec.pk]),
            {'action': 'update_status', 'status': 'in_progress', 'remark': 'Reopen?'},
        )
        self.assertEqual(resp_after_close.status_code, 403)

    def test_emergency_claim_is_atomic_and_first_security_wins(self):
        sec2 = User.objects.create_user(enrollment_no='SEC02', email='sec2@c.edu', role='security')
        self.client.force_login(self.security)
        self.client.post(reverse('dashboard:claim_emergency', args=[self.inc_emerg.pk]))
        self.inc_emerg.refresh_from_db()
        self.assertEqual(self.inc_emerg.assigned_to, self.security)
        self.assertEqual(self.inc_emerg.status, 'assigned')

        # Second security user clicking Claim should NOT overwrite assigned_to
        self.client.force_login(sec2)
        resp = self.client.post(reverse('dashboard:claim_emergency', args=[self.inc_emerg.pk]), follow=True)
        self.inc_emerg.refresh_from_db()
        self.assertEqual(self.inc_emerg.assigned_to, self.security)
        self.assertContains(resp, 'already claimed by SEC01')


class SensitiveCasesAndAuditLogTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.normal_faculty = User.objects.create_user(
            enrollment_no='FAC01', email='f1@c.edu', role='faculty', department='Committee', is_designated_faculty=False
        )
        self.designated_faculty = User.objects.create_user(
            enrollment_no='FAC_DES', email='fd@c.edu', role='faculty', department='CSE', is_designated_faculty=True
        )
        self.committee = User.objects.create_user(
            enrollment_no='COM01', email='com@c.edu', role='committee', department='Committee'
        )
        self.admin = User.objects.create_user(
            enrollment_no='ADM01', email='adm@c.edu', role='admin', department='Admin'
        )

        self.sensitive_cat = Category.objects.create(
            name='Harassment/Safety', default_priority='high', department='Committee', is_sensitive=True
        )
        self.location = Location.objects.create(building='Hostel 1', floor='2nd', room='Corridor')
        self.sensitive_inc = Incident.objects.create(
            reporter=self.student,
            category=self.sensitive_cat,
            location=self.location,
            description='Sensitive complaint.',
            accused=self.committee,
        )

    def test_normal_faculty_cannot_see_or_open_sensitive_incident(self):
        self.client.force_login(self.normal_faculty)
        list_resp = self.client.get(reverse('dashboard:staff_dashboard'))
        self.assertNotContains(list_resp, self.sensitive_inc.ticket_id)

        detail_resp = self.client.get(reverse('dashboard:staff_incident_detail', args=[self.sensitive_inc.pk]))
        self.assertEqual(detail_resp.status_code, 403)

    def test_conflict_rule_blocks_accused_committee_member(self):
        self.client.force_login(self.committee)
        list_resp = self.client.get(reverse('dashboard:staff_dashboard'))
        self.assertNotContains(list_resp, self.sensitive_inc.ticket_id)

        detail_resp = self.client.get(reverse('dashboard:staff_incident_detail', args=[self.sensitive_inc.pk]))
        self.assertEqual(detail_resp.status_code, 403)

    def test_designated_faculty_can_view_and_creates_access_log(self):
        self.client.force_login(self.designated_faculty)
        detail_resp = self.client.get(reverse('dashboard:staff_incident_detail', args=[self.sensitive_inc.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertEqual(
            AccessLog.objects.filter(incident=self.sensitive_inc, viewed_by=self.designated_faculty).count(),
            1,
        )

    def test_access_log_page_is_admin_only(self):
        self.client.force_login(self.normal_faculty)
        self.assertEqual(self.client.get(reverse('dashboard:access_logs')).status_code, 403)

        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('dashboard:access_logs')).status_code, 200)


class SLAEscalationTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.admin = User.objects.create_user(enrollment_no='ADM01', email='adm@c.edu', role='admin')
        self.cat = Category.objects.create(name='Electrical Fault', default_priority='high', department='Electrical')
        self.loc = Location.objects.create(building='Block A', floor='1st', room='101')

    def test_check_sla_escalates_only_overdue_open_incidents(self):
        now = timezone.now()
        overdue = Incident.objects.create(
            reporter=self.student, category=self.cat, location=self.loc,
            description='Overdue issue', status='submitted', due_at=now - timedelta(minutes=5),
        )
        not_due = Incident.objects.create(
            reporter=self.student, category=self.cat, location=self.loc,
            description='Future due', status='submitted', due_at=now + timedelta(hours=2),
        )
        already_resolved = Incident.objects.create(
            reporter=self.student, category=self.cat, location=self.loc,
            description='Resolved issue', status='resolved', due_at=now - timedelta(hours=1),
        )

        mail.outbox.clear()
        out = StringIO()
        call_command('check_sla', stdout=out)

        overdue.refresh_from_db()
        not_due.refresh_from_db()
        already_resolved.refresh_from_db()

        self.assertEqual(overdue.status, 'escalated')
        self.assertEqual(not_due.status, 'submitted')
        self.assertEqual(already_resolved.status, 'resolved')
        self.assertTrue(StatusLog.objects.filter(incident=overdue, new_status='escalated').exists())
        self.assertIn('Escalated 1 overdue incident(s).', out.getvalue())

        # Admin email should be sent (plus StatusLog notification to reporter)
        admin_alerts = [m for m in mail.outbox if 'adm@c.edu' in m.to]
        self.assertEqual(len(admin_alerts), 1)
        self.assertIn(overdue.ticket_id, admin_alerts[0].body)


class MapAndAnalyticsTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(
            enrollment_no='STU_SECRET', email='s@c.edu', first_name='Secret Name', role='student'
        )
        self.faculty = User.objects.create_user(enrollment_no='FAC01', email='f@c.edu', role='faculty', department='CSE')
        self.admin = User.objects.create_user(enrollment_no='ADM01', email='adm@c.edu', role='admin')
        self.cat = Category.objects.create(name='Electrical Fault', default_priority='high', department='Electrical')
        self.loc = Location.objects.create(
            building='Block A', floor='1st', room='101', latitude=28.5450, longitude=77.1926
        )
        self.inc = Incident.objects.create(
            reporter=self.student, category=self.cat, location=self.loc, description='Sparking outlet'
        )

    def test_admin_can_view_map_analytics_and_anonymized_csv(self):
        self.client.force_login(self.faculty)
        self.assertEqual(self.client.get(reverse('dashboard:campus_map')).status_code, 403)
        self.assertEqual(self.client.get(reverse('dashboard:analytics')).status_code, 403)

        self.client.force_login(self.admin)
        map_resp = self.client.get(reverse('dashboard:campus_map'))
        self.assertEqual(map_resp.status_code, 200)
        self.assertContains(map_resp, 'leaflet')

        analytics_resp = self.client.get(reverse('dashboard:analytics'))
        self.assertEqual(analytics_resp.status_code, 200)
        self.assertContains(analytics_resp, 'Total Incidents')

        csv_resp = self.client.get(reverse('dashboard:export_analytics_csv'))
        self.assertEqual(csv_resp.status_code, 200)
        csv_text = csv_resp.content.decode('utf-8')
        self.assertIn(self.inc.ticket_id, csv_text)
        self.assertNotIn('Secret Name', csv_text)
        self.assertNotIn('STU_SECRET', csv_text)


class SeedDemoTests(TestCase):
    def test_seed_demo_is_idempotent_and_creates_80_incidents(self):
        call_command('seed_demo')
        self.assertEqual(User.objects.filter(enrollment_no__startswith='DEMO_').count(), 6)
        self.assertEqual(Incident.objects.filter(reporter__enrollment_no__startswith='DEMO_').count(), 80)

        # Running a second time should not duplicate incidents
        call_command('seed_demo')
        self.assertEqual(Incident.objects.filter(reporter__enrollment_no__startswith='DEMO_').count(), 80)


class RoomQRCodesTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.admin = User.objects.create_user(enrollment_no='ADM01', email='adm@c.edu', role='admin')
        self.loc = Location.objects.create(building='Academic Block A', floor='2nd Floor', room='CSE Lab 2')

    def test_staff_can_view_room_qr_codes_and_student_forbidden(self):
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(reverse('dashboard:room_qr_codes')).status_code, 403)

        self.client.force_login(self.admin)
        resp = self.client.get(reverse('dashboard:room_qr_codes'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'CSE Lab 2')


class StudentReassuranceTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.faculty = User.objects.create_user(
            enrollment_no='FAC01', email='f@c.edu', role='faculty', department='Electrical'
        )
        self.cat = Category.objects.create(name='Electrical Fault', default_priority='high', department='Electrical')
        self.loc = Location.objects.create(building='Block A', floor='1st', room='101')
        self.inc = Incident.objects.create(
            reporter=self.student, category=self.cat, location=self.loc, description='Light broken'
        )

    def test_faculty_can_set_reassurance_and_student_sees_it(self):
        self.client.force_login(self.faculty)
        target_date = (timezone.localdate() + timedelta(days=1)).isoformat()
        self.client.post(
            reverse('dashboard:staff_incident_detail', args=[self.inc.pk]),
            {
                'action': 'update_status',
                'status': 'in_progress',
                'expected_resolution_date': target_date,
                'reassurance_note': 'Report accepted — will be resolved tomorrow.',
                'remark': 'Technician assigned.',
            },
        )
        self.inc.refresh_from_db()
        self.assertEqual(self.inc.reassurance_note, 'Report accepted — will be resolved tomorrow.')

        self.client.force_login(self.student)
        detail_resp = self.client.get(reverse('incidents:incident_detail', args=[self.inc.pk]))
        self.assertContains(detail_resp, 'Report accepted — will be resolved tomorrow.')


class DomainRoleFilteringTests(TestCase):
    def setUp(self):
        self.student = User.objects.create_user(enrollment_no='STU01', email='s@c.edu', role='student')
        self.electrician = User.objects.create_user(
            enrollment_no='ELEC01', email='e@c.edu', role='electrician', department=''
        )
        self.cleaner = User.objects.create_user(
            enrollment_no='CLN01', email='c@c.edu', role='cleaner', department=''
        )
        self.cat_elec = Category.objects.create(name='Electrical Fault', default_priority='high', department='Electrical')
        self.cat_clean = Category.objects.create(name='Cleanliness', default_priority='low', department='Housekeeping')
        self.loc = Location.objects.create(building='Block A', floor='1st', room='101')
        self.inc_elec = Incident.objects.create(
            reporter=self.student, category=self.cat_elec, location=self.loc, description='Fan broken'
        )
        self.inc_clean = Incident.objects.create(
            reporter=self.student, category=self.cat_clean, location=self.loc, description='Floor dirty'
        )

    def test_electrician_and_cleaner_see_only_their_domain(self):
        self.client.force_login(self.electrician)
        resp_e = self.client.get(reverse('dashboard:staff_dashboard'))
        self.assertContains(resp_e, self.inc_elec.ticket_id)
        self.assertNotContains(resp_e, self.inc_clean.ticket_id)

        self.client.force_login(self.cleaner)
        resp_c = self.client.get(reverse('dashboard:staff_dashboard'))
        self.assertContains(resp_c, self.inc_clean.ticket_id)
        self.assertNotContains(resp_c, self.inc_elec.ticket_id)

    def test_staff_cannot_escalate_to_admin_via_domain_form(self):
        self.client.force_login(self.electrician)
        resp = self.client.post(
            reverse('dashboard:update_staff_domain'),
            {'role': 'admin', 'department': 'Admin'},
        )
        self.assertEqual(resp.status_code, 403)

    def test_admin_can_filter_by_priority_department_and_role(self):
        admin = User.objects.create_user(enrollment_no='ADM_F', email='af@c.edu', role='admin')
        self.client.force_login(admin)

        dept_resp = self.client.get(reverse('dashboard:staff_dashboard') + '?department=Electrical')
        self.assertContains(dept_resp, self.inc_elec.ticket_id)
        self.assertNotContains(dept_resp, self.inc_clean.ticket_id)

        role_resp = self.client.get(reverse('dashboard:staff_dashboard') + '?role=cleaner')
        self.assertContains(role_resp, self.inc_clean.ticket_id)
        self.assertNotContains(role_resp, self.inc_elec.ticket_id)
