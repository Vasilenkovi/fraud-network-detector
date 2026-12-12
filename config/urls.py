from django.contrib import admin
from django.urls import include, path
from django.contrib.auth import views as auth_views

from django.shortcuts import redirect
from django.templatetags.static import static


def favicon(request):
    return redirect(static("fraud_graph/favicon.svg"))


urlpatterns = [
    path("favicon.ico", favicon, name="favicon"),
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(template_name="registration/login.html", redirect_authenticated_user=True), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("api/", include("api.urls")),
    path("", include("dashboard.urls")),
]
