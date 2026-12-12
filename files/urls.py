from django.urls import path

from . import views as v

urlpatterns = [
    path("upload/start/", v.upload_start, name="upload_start"),
    path("upload/sign/", v.upload_sign, name="upload_sign"),
    path("upload/parts/", v.upload_parts, name="upload_parts"),
    path("upload/complete/", v.upload_complete, name="upload_complete"),
    path("upload/resolve/", v.upload_resolve, name="upload_resolve"),
    path("upload/abort/", v.upload_abort, name="upload_abort"),
    path("<int:pk>/", v.file_detail, name="file_detail"),
    path("<int:pk>/remove/", v.file_remove, name="file_remove"),
    path("v/<int:vid>/open/", v.version_open, name="version_open"),
    path("v/<int:vid>/download/", v.version_download, name="version_download"),
]
