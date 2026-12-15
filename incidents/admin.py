from django.contrib import admin
from .models import AccessLog, Attachment, Category, Feedback, Incident, Location, PlatformFeedback, StatusLog


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'default_priority', 'department', 'is_sensitive')
    list_filter = ('default_priority', 'is_sensitive', 'department')
    search_fields = ('name', 'department')


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ('building', 'floor', 'room', 'latitude', 'longitude')
    list_filter = ('building',)
    search_fields = ('building', 'floor', 'room')


@admin.register(Incident)
class IncidentAdmin(admin.ModelAdmin):
    list_display = ('ticket_id', 'category', 'location', 'priority', 'status', 'is_emergency', 'reporter', 'created_at')
    list_filter = ('status', 'priority', 'is_emergency', 'category')
    search_fields = ('ticket_id', 'description', 'reporter__enrollment_no')
    readonly_fields = ('ticket_id', 'created_at')


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ('incident', 'file', 'uploaded_at')


@admin.register(StatusLog)
class StatusLogAdmin(admin.ModelAdmin):
    list_display = ('incident', 'old_status', 'new_status', 'changed_by', 'timestamp')
    list_filter = ('new_status',)


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ('incident', 'rating', 'reopened', 'created_at')
    list_filter = ('rating', 'reopened')


@admin.register(AccessLog)
class AccessLogAdmin(admin.ModelAdmin):
    list_display = ('incident', 'viewed_by', 'viewed_at', 'reason')
    list_filter = ('viewed_at',)
    search_fields = ('incident__ticket_id', 'viewed_by__enrollment_no', 'reason')


@admin.register(PlatformFeedback)
class PlatformFeedbackAdmin(admin.ModelAdmin):
    list_display = ('user', 'category', 'rating', 'created_at')
    list_filter = ('category', 'rating')
    search_fields = ('user__enrollment_no', 'message')
