from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    path('', views.home_view, name='home'),
    path('accounts/login/', views.login_step1, name='login'),
    path('accounts/verify-otp/', views.verify_otp, name='verify_otp'),
    path('accounts/resend-otp/', views.resend_otp, name='resend_otp'),
    path('accounts/logout/', views.logout_view, name='logout'),
]
