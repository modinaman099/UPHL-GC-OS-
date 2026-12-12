from django.urls import path

from . import views as v

urlpatterns = [
    path("projects/<int:pk>/execution/", v.execution, name="execution"),
    path("projects/<int:pk>/execution/template/", v.apply_phase_template, name="apply_phase_template"),
    path("projects/<int:project_pk>/work-phases/new/", v.workphase_form, name="workphase_create"),
    path("work-phases/<int:pk>/", v.workphase_form, name="workphase_edit"),
    path("projects/<int:project_pk>/schedule/new/", v.schedule_form, name="schedule_create"),
    path("projects/<int:project_pk>/schedule/<int:pk>/", v.schedule_form, name="schedule_edit"),
    path("projects/<int:project_pk>/receipts/new/", v.receipt_form, name="receipt_create"),
    path("receipts/<int:pk>/", v.receipt_detail, name="receipt_detail"),
    path("projects/<int:project_pk>/updates/new/", v.update_form, name="update_create"),
    path("updates/<int:pk>/", v.update_detail, name="update_detail"),
    path("tasks/", v.my_tasks, name="my_tasks"),
    path("tasks/<int:pk>/", v.task_detail, name="task_detail"),
    path("projects/<int:pk>/tasks/", v.project_tasks, name="project_tasks"),
    path("projects/<int:project_pk>/tasks/new/", v.task_assign, name="task_assign"),
    path("issues/", v.issues, name="issues"),
]
