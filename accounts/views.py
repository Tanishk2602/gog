import json
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import check_password, make_password
from django.core.mail import send_mail
from django.db.models import Count, Q
from django.shortcuts import redirect, render
from django.utils import timezone

from incidents.models import Incident
from .forms import EnrollmentForm, OTPVerifyForm
from .models import EmailOTP, StudentRecord, User


def mask_email(email):
    """Mask an email like tanishq@college.edu -> t*****@college.edu."""
    local, domain = email.split('@', 1)
    return f"{local[0]}*****@{domain}"


def _send_new_otp(student):
    """Generate a 6-digit OTP, hash it, save EmailOTP, and email the student."""
    now = timezone.now()

    # Block issuing a new OTP if the account is currently locked out
    locked_otp = EmailOTP.objects.filter(
        enrollment_no=student.enrollment_no,
        locked_until__gt=now,
    ).order_by('-created_at').first()
    if locked_otp:
        remaining = int((locked_otp.locked_until - now).total_seconds() // 60) + 1
        return None, f"Too many failed attempts. Try again in {remaining} minute(s)."

    # Enforce 60-second resend cooldown
    recent_otp = EmailOTP.objects.filter(
        enrollment_no=student.enrollment_no,
        created_at__gt=now - timedelta(seconds=60),
        is_used=False,
    ).order_by('-created_at').first()
    if recent_otp:
        wait_sec = int((recent_otp.created_at + timedelta(seconds=60) - now).total_seconds()) + 1
        return None, f"Please wait {wait_sec} second(s) before requesting a new OTP."

    # Invalidate older unused OTPs for this enrollment number
    EmailOTP.objects.filter(enrollment_no=student.enrollment_no, is_used=False).update(is_used=True)

    # Generate cryptographically secure 6-digit OTP
    otp_code = f"{secrets.randbelow(1000000):06d}"

    otp_obj = EmailOTP.objects.create(
        enrollment_no=student.enrollment_no,
        otp_hash=make_password(otp_code),
        expires_at=now + timedelta(minutes=10),
    )

    send_mail(
        subject='Smart Campus Login OTP',
        message=(
            f"Hello {student.name},\n\n"
            f"Your login OTP is: {otp_code}\n"
            f"It is valid for 10 minutes. Do not share it with anyone."
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[student.college_email],
        fail_silently=False,
    )
    return otp_obj, None


def login_step1(request):
    """Step 1: Verify enrollment number + password, then send 6-digit OTP to email/Gmail."""
    if request.user.is_authenticated:
        return redirect('accounts:home')

    form = EnrollmentForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        enrollment_no = form.cleaned_data['enrollment_no'].strip()
        raw_password = form.cleaned_data['password']
        student = StudentRecord.objects.filter(enrollment_no=enrollment_no).first()
        existing_user = User.objects.filter(enrollment_no=enrollment_no).first()

        if not student and not existing_user:
            messages.error(request, 'Enrollment number is not registered.')
            return render(request, 'accounts/login_step1.html', {'form': form})

        # Verify password if user already has a usable password
        if existing_user and existing_user.has_usable_password():
            if not existing_user.check_password(raw_password):
                messages.error(request, 'Invalid enrollment number or password.')
                return render(request, 'accounts/login_step1.html', {'form': form})
            request.session.pop('pending_password_hash', None)
        else:
            # First-time password setup: hold hash in session until OTP is verified
            request.session['pending_password_hash'] = make_password(raw_password)

        target_email = student.college_email if student else existing_user.email
        target_name = student.name if student else (existing_user.first_name or existing_user.enrollment_no)

        # Build a lightweight object for _send_new_otp if user exists without StudentRecord
        otp_target = student or type(
            'UserTarget',
            (),
            {'enrollment_no': existing_user.enrollment_no, 'college_email': target_email, 'name': target_name},
        )()

        otp_obj, error = _send_new_otp(otp_target)
        if error:
            messages.error(request, error)
            if EmailOTP.objects.filter(enrollment_no=enrollment_no, is_used=False).exists():
                request.session['otp_enrollment_no'] = enrollment_no
                request.session['masked_email'] = mask_email(target_email)
                return redirect('accounts:verify_otp')
            return render(request, 'accounts/login_step1.html', {'form': form})

        request.session['otp_enrollment_no'] = enrollment_no
        request.session['masked_email'] = mask_email(target_email)
        messages.success(request, f"OTP sent to {request.session['masked_email']}.")
        return redirect('accounts:verify_otp')

    return render(request, 'accounts/login_step1.html', {'form': form})


def verify_otp(request):
    """Step 2: Verify the 6-digit OTP, check expiry/attempts/lockout, and log in."""
    enrollment_no = request.session.get('otp_enrollment_no')
    masked_email = request.session.get('masked_email', '')
    if not enrollment_no:
        return redirect('accounts:login')

    form = OTPVerifyForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        entered_otp = form.cleaned_data['otp'].strip()
        now = timezone.now()

        otp_obj = EmailOTP.objects.filter(enrollment_no=enrollment_no).order_by('-created_at').first()
        if not otp_obj:
            messages.error(request, 'No OTP found. Please request a new one.')
            return redirect('accounts:login')

        if otp_obj.locked_until and now < otp_obj.locked_until:
            remaining = int((otp_obj.locked_until - now).total_seconds() // 60) + 1
            messages.error(request, f"Account locked due to too many wrong attempts. Try again in {remaining} minute(s).")
            return render(request, 'accounts/verify_otp.html', {'form': form, 'masked_email': masked_email})

        if otp_obj.is_used:
            messages.error(request, 'This OTP has already been used. Please request a new one.')
            return render(request, 'accounts/verify_otp.html', {'form': form, 'masked_email': masked_email})

        if now > otp_obj.expires_at:
            messages.error(request, 'This OTP has expired. Please request a new one.')
            return render(request, 'accounts/verify_otp.html', {'form': form, 'masked_email': masked_email})

        if not check_password(entered_otp, otp_obj.otp_hash):
            otp_obj.attempts += 1
            if otp_obj.attempts >= 5:
                otp_obj.locked_until = now + timedelta(minutes=15)
                otp_obj.save()
                messages.error(request, 'Too many wrong attempts. Locked for 15 minutes.')
            else:
                otp_obj.save()
                left = 5 - otp_obj.attempts
                messages.error(request, f'Invalid OTP. {left} attempt(s) remaining.')
            return render(request, 'accounts/verify_otp.html', {'form': form, 'masked_email': masked_email})

        # OTP is valid: mark used and log the user in
        otp_obj.is_used = True
        otp_obj.save()

        student = StudentRecord.objects.filter(enrollment_no=enrollment_no).first()
        if student:
            user, _ = User.objects.get_or_create(
                enrollment_no=student.enrollment_no,
                defaults={
                    'email': student.college_email,
                    'first_name': student.name,
                    'mobile': student.mobile,
                    'role': student.role,
                    'department': student.department,
                },
            )
        else:
            user = User.objects.get(enrollment_no=enrollment_no)

        pending_pw_hash = request.session.pop('pending_password_hash', None)
        if pending_pw_hash and not user.has_usable_password():
            user.password = pending_pw_hash
            user.save(update_fields=['password'])

        login(request, user)
        request.session.pop('otp_enrollment_no', None)
        request.session.pop('masked_email', None)
        messages.success(request, f'Welcome, {user.first_name or user.enrollment_no}!')
        return redirect('accounts:home')

    return render(request, 'accounts/verify_otp.html', {'form': form, 'masked_email': masked_email})


def resend_otp(request):
    """Resend a new OTP if the 60-second cooldown has passed."""
    if request.method != 'POST':
        return redirect('accounts:verify_otp')

    enrollment_no = request.session.get('otp_enrollment_no')
    if not enrollment_no:
        return redirect('accounts:login')

    student = StudentRecord.objects.filter(enrollment_no=enrollment_no).first()
    if not student:
        return redirect('accounts:login')

    _, error = _send_new_otp(student)
    if error:
        messages.error(request, error)
    else:
        messages.success(request, f"A new OTP has been sent to {mask_email(student.college_email)}.")
    return redirect('accounts:verify_otp')


def logout_view(request):
    """Log out the current user and redirect to login."""
    logout(request)
    messages.info(request, 'You have been logged out.')
    return redirect('accounts:login')


@login_required
def home_view(request):
    """Interactive user dashboard with KPI cards, recent incidents, and category chart."""
    my_qs = Incident.objects.filter(reporter=request.user).select_related('category', 'location')
    kpi = my_qs.aggregate(
        total=Count('id'),
        resolved=Count('id', filter=Q(status__in=['resolved', 'closed'])),
        in_progress=Count('id', filter=Q(status='in_progress')),
        pending=Count('id', filter=Q(status__in=['submitted', 'assigned', 'escalated'])),
    )
    recent_incidents = my_qs.order_by('-created_at')[:5]
    resolved_unrated = my_qs.filter(status='resolved', feedbacks__isnull=True).order_by('-resolved_at', '-created_at')
    cat_rows = my_qs.values('category__name').annotate(total=Count('id')).order_by('-total')

    total = kpi['total'] or 0
    resolution_rate = round((kpi['resolved'] / total) * 100) if total else 0
    pct_resolved = round((kpi['resolved'] / total) * 100) if total else 0
    pct_in_progress = round((kpi['in_progress'] / total) * 100) if total else 0
    pct_pending = max(0, 100 - pct_resolved - pct_in_progress) if total else 0

    context = {
        'kpi': kpi,
        'resolution_rate': resolution_rate,
        'pct_resolved': pct_resolved,
        'pct_in_progress': pct_in_progress,
        'pct_pending': pct_pending,
        'recent_incidents': recent_incidents,
        'resolved_unrated': resolved_unrated,
        'cat_labels_json': json.dumps([r['category__name'] for r in cat_rows]),
        'cat_counts_json': json.dumps([r['total'] for r in cat_rows]),
    }
    return render(request, 'accounts/home.html', context)
