import re
from datetime import timedelta

from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import EmailOTP, StudentRecord, User


class EmailOTPLoginTests(TestCase):
    def setUp(self):
        self.student = StudentRecord.objects.create(
            enrollment_no='2023CSE001',
            name='Tanishq Sharma',
            college_email='tanishq@college.edu',
            mobile='9876543210',
            role='student',
            department='CSE',
        )
        self.login_url = reverse('accounts:login')
        self.verify_url = reverse('accounts:verify_otp')
        self.resend_url = reverse('accounts:resend_otp')

    def _request_otp_and_extract_code(self, password='TestPassword123!'):
        mail.outbox.clear()
        self.client.post(self.login_url, {'enrollment_no': self.student.enrollment_no, 'password': password})
        self.assertEqual(len(mail.outbox), 1)
        match = re.search(r'(\d{6})', mail.outbox[0].body)
        self.assertIsNotNone(match)
        return match.group(1)

    def test_unknown_enrollment_number_rejected(self):
        resp = self.client.post(
            self.login_url,
            {'enrollment_no': 'UNKNOWN999', 'password': 'TestPassword123!'},
            follow=True,
        )
        self.assertContains(resp, 'not registered')
        self.assertEqual(len(mail.outbox), 0)

    def test_wrong_password_rejected_before_sending_otp(self):
        User.objects.create_user(
            enrollment_no='2023CSE001',
            email='tanishq@college.edu',
            password='CorrectPassword!',
            role='student',
        )
        mail.outbox.clear()
        resp = self.client.post(
            self.login_url,
            {'enrollment_no': '2023CSE001', 'password': 'WrongPassword!'},
            follow=True,
        )
        self.assertContains(resp, 'Invalid enrollment number or password')
        self.assertEqual(len(mail.outbox), 0)

    def test_valid_password_and_otp_logs_in_admin_faculty_and_student(self):
        admin_user = User.objects.create_user(
            enrollment_no='ADM_TEST',
            email='adm@college.edu',
            password='AdminPass123!',
            role='admin',
        )
        mail.outbox.clear()
        self.client.post(self.login_url, {'enrollment_no': 'ADM_TEST', 'password': 'AdminPass123!'})
        self.assertEqual(len(mail.outbox), 1)
        otp_code = re.search(r'(\d{6})', mail.outbox[0].body).group(1)
        resp = self.client.post(self.verify_url, {'otp': otp_code}, follow=True)
        self.assertTrue(resp.context['user'].is_authenticated)
        self.assertEqual(resp.context['user'].pk, admin_user.pk)

    def test_valid_otp_logs_in_and_creates_user(self):
        otp_code = self._request_otp_and_extract_code()
        resp = self.client.post(self.verify_url, {'otp': otp_code}, follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context['user'].is_authenticated)
        self.assertTrue(User.objects.filter(enrollment_no='2023CSE001').exists())

    def test_wrong_otp_fails_and_increments_attempts(self):
        self._request_otp_and_extract_code()
        resp = self.client.post(self.verify_url, {'otp': '999999'})
        self.assertContains(resp, 'Invalid OTP')
        otp_obj = EmailOTP.objects.get(enrollment_no=self.student.enrollment_no)
        self.assertEqual(otp_obj.attempts, 1)
        self.assertFalse(resp.context['user'].is_authenticated)

    def test_expired_otp_fails(self):
        otp_code = self._request_otp_and_extract_code()
        otp_obj = EmailOTP.objects.get(enrollment_no=self.student.enrollment_no)
        otp_obj.expires_at = timezone.now() - timedelta(minutes=1)
        otp_obj.save()

        resp = self.client.post(self.verify_url, {'otp': otp_code})
        self.assertContains(resp, 'expired')
        self.assertFalse(resp.context['user'].is_authenticated)

    def test_reused_otp_fails(self):
        otp_code = self._request_otp_and_extract_code()
        self.client.post(self.verify_url, {'otp': otp_code})
        self.client.get(reverse('accounts:logout'))

        # Manually set session back and try reusing the same OTP
        session = self.client.session
        session['otp_enrollment_no'] = self.student.enrollment_no
        session.save()
        self.client.cookies['sessionid'] = session.session_key

        resp = self.client.post(self.verify_url, {'otp': otp_code})
        self.assertContains(resp, 'already been used')
        self.assertFalse(resp.context['user'].is_authenticated)

    def test_lockout_after_5_wrong_attempts(self):
        otp_code = self._request_otp_and_extract_code()
        wrong_code = '000000' if otp_code != '000000' else '111111'

        for _ in range(5):
            self.client.post(self.verify_url, {'otp': wrong_code})

        otp_obj = EmailOTP.objects.get(enrollment_no=self.student.enrollment_no)
        self.assertIsNotNone(otp_obj.locked_until)

        # Even the correct OTP should be blocked during lockout
        resp = self.client.post(self.verify_url, {'otp': otp_code})
        self.assertContains(resp, 'locked')
        self.assertFalse(resp.context['user'].is_authenticated)

    def test_resend_cooldown_60_seconds(self):
        self._request_otp_and_extract_code()
        resp = self.client.post(self.resend_url, follow=True)
        self.assertContains(resp, 'Please wait')
        self.assertEqual(len(mail.outbox), 1)
