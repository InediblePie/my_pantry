"""Connect Django authentication/admin routes and the household application routes."""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
# Django handles login/logout and admin; the pantry namespace owns the household pages.
urlpatterns = [
    path("admin/", admin.site.urls),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("", include("pantry.urls")),
]
