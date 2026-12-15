from django.urls import path
from . import views

app_name = 'dashboard'

urlpatterns = [
    path('', views.staff_dashboard, name='staff_dashboard'),
    path('incidents/<int:pk>/', views.staff_incident_detail, name='staff_incident_detail'),
    path('incidents/<int:pk>/claim/', views.claim_emergency, name='claim_emergency'),
    path('access-logs/', views.access_log_list, name='access_logs'),
    path('map/', views.campus_map_view, name='campus_map'),
    path('analytics/', views.analytics_view, name='analytics'),
    path('analytics/export-csv/', views.export_analytics_csv, name='export_analytics_csv'),
    path('qr-codes/', views.room_qr_codes, name='room_qr_codes'),
    path('update-domain/', views.update_staff_domain, name='update_staff_domain'),
]
