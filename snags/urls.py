from django.urls import path

from . import views as v

urlpatterns = [
    path("projects/<int:pk>/snags/", v.snags, name="snags"),
    path("projects/<int:project_pk>/snags/new/", v.snag_create, name="snag_create"),
    path("snags/", v.my_snags, name="my_snags"),
    path("snags/<int:pk>/", v.snag_detail, name="snag_detail"),
    path("snags/<int:pk>/update/", v.snag_update, name="snag_update"),
]
