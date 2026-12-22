from django.urls import path
from feed import views

app_name = "feed"

urlpatterns = [
    path("", views.feed_home_view, name="home"),
    path("story/<int:story_id>/", views.story_detail_view, name="story_detail"),
    path("posts/<int:post_id>/comment/", views.add_comment_ajax, name="add_comment_ajax"),
    path("posts/<int:post_id>/edit/", views.edit_post_ajax, name="edit_post_ajax"),
]