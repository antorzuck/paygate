from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "PayGate অ্যাডমিন"
admin.site.site_title = "PayGate"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("payments.urls")),
]
