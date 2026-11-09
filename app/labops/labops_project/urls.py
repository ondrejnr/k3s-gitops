from django.contrib import admin
from django.urls import include, path

from services.views import admin_login, healthz, readyz

admin.site.site_header = "LabOps administration"
admin.site.site_title = "LabOps"
admin.site.index_title = "Service catalog"

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("readyz", readyz, name="readyz"),
    path("labops/admin/login/", admin_login, name="admin-login"),
    path("labops/oidc/", include("mozilla_django_oidc.urls")),
    path("labops/admin/", admin.site.urls),
    path("labops/", include("services.urls")),
]