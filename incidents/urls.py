from django.urls import path
from . import views

app_name = 'incidents'

urlpatterns = [
    path('report/', views.report_incident, name='report'),
    path('emergency/', views.emergency_report, name='emergency_report'),
    path('feedback/', views.student_feedback, name='feedback'),
    path('my-complaints/', views.my_complaints, name='my_complaints'),
    path('<int:pk>/', views.incident_detail, name='incident_detail'),
]
