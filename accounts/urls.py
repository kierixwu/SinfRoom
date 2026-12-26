from django.urls import path
from accounts import views

app_name = "accounts"

urlpatterns = [
    path("register/", views.register_view, name="register"),
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("requests/", views.follow_requests_view, name="follow_requests"),
    path("search/", views.search_view, name="search"),
    path("<str:username>/", views.profile_view, name="profile"),
    path("search/", views.search_view, name="search"),
]