from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import EmailOTP, StudentRecord, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """Admin configuration for the custom User model."""

    model = User
    list_display = ('enrollment_no', 'email', 'first_name', 'role', 'department', 'is_staff')
    list_filter = ('role', 'department', 'is_staff', 'is_active')
    search_fields = ('enrollment_no', 'email', 'first_name', 'mobile', 'department')
    ordering = ('enrollment_no',)

    fieldsets = (
        (None, {'fields': ('enrollment_no', 'password')}),
        ('Personal Info', {'fields': ('first_name', 'last_name', 'email', 'mobile', 'role', 'department', 'is_designated_faculty')}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Important dates', {'fields': ('last_login', 'date_joined')}),
    )

    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('enrollment_no', 'email', 'mobile', 'role', 'department', 'password1', 'password2'),
        }),
    )


@admin.register(StudentRecord)
class StudentRecordAdmin(admin.ModelAdmin):
    """Admin configuration for the pre-loaded StudentRecord master list."""

    list_display = ('enrollment_no', 'name', 'college_email', 'mobile', 'role', 'department')
    list_filter = ('role', 'department')
    search_fields = ('enrollment_no', 'name', 'college_email', 'mobile', 'department')
    ordering = ('enrollment_no',)


@admin.register(EmailOTP)
class EmailOTPAdmin(admin.ModelAdmin):
    """Admin view for OTP login records (read-only helpful debugging)."""

    list_display = ('enrollment_no', 'created_at', 'expires_at', 'attempts', 'is_used', 'locked_until')
    list_filter = ('is_used',)
    search_fields = ('enrollment_no',)
    ordering = ('-created_at',)
