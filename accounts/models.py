from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models

# Shared role choices used by both User and StudentRecord
ROLE_CHOICES = [
    ('student', 'Student'),
    ('staff', 'Staff'),
    ('faculty', 'Faculty'),
    ('electrician', 'Electrician'),
    ('plumber', 'Plumber'),
    ('cleaner', 'Cleaner'),
    ('maintenance', 'Maintenance'),
    ('security', 'Security'),
    ('committee', 'Committee'),
    ('admin', 'Admin'),
]


class CustomUserManager(BaseUserManager):
    """Custom manager so Django creates users and superusers with enrollment_no."""

    def create_user(self, enrollment_no, email=None, password=None, **extra_fields):
        if not enrollment_no:
            raise ValueError('Enrollment number is required.')
        email = self.normalize_email(email) if email else ''
        user = self.model(enrollment_no=enrollment_no, email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, enrollment_no, email=None, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('role', 'admin')

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')

        return self.create_user(enrollment_no, email, password, **extra_fields)


class User(AbstractUser):
    """Custom user model that logs in with enrollment_no instead of username."""

    username = None
    enrollment_no = models.CharField(max_length=30, unique=True)
    mobile = models.CharField(max_length=15, unique=True, null=True, blank=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='student')
    department = models.CharField(max_length=100, blank=True)
    is_designated_faculty = models.BooleanField(default=False)

    USERNAME_FIELD = 'enrollment_no'
    REQUIRED_FIELDS = ['email']

    objects = CustomUserManager()

    def __str__(self):
        return f"{self.enrollment_no} ({self.role})"


class StudentRecord(models.Model):
    """Pre-loaded college master list of valid students and staff."""

    enrollment_no = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=120)
    college_email = models.EmailField()
    mobile = models.CharField(max_length=15, unique=True, null=True, blank=True)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='student')
    department = models.CharField(max_length=100, blank=True)
    is_designated_faculty = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.enrollment_no} - {self.name}"


class EmailOTP(models.Model):
    """Stores hashed 6-digit login OTPs with expiry, attempt count, and lockout."""

    enrollment_no = models.CharField(max_length=30, db_index=True)
    otp_hash = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    is_used = models.BooleanField(default=False)
    locked_until = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"OTP for {self.enrollment_no} (used={self.is_used})"

