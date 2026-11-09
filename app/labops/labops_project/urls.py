from django.contrib import admin
from django.urls import include, path

from services.views import healthz, readyz

admin.site.site_header = "LabOps administration"
admin.site.site_title = "LabOps"
admin.site.index_title = "Service catalog"

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("readyz", readyz, name="readyz"),
    path("labops/admin/", admin.site.urls),
    path("labops/", include("services.urls")),
]