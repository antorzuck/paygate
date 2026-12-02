from django.urls import path

from . import views

urlpatterns = [
    path("health/", views.health),
    path("api/v1/payments/create", views.api_create),
    path("api/v1/payments/verify", views.api_verify),
    path("api/device/sms", views.device_sms),
    path("api/device/heartbeat", views.device_heartbeat),
    path("pay/<str:invoice_id>/", views.checkout, name="checkout"),
    path("pay/<str:invoice_id>/submit/", views.checkout_submit),
    path("pay/<str:invoice_id>/status/", views.checkout_status),
]
