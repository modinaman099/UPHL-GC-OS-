from django.apps import AppConfig


class FilesConfig(AppConfig):
    name = "files"

    def ready(self):
        from core.models import Project
        from core.perms import visible_projects

        from . import registry

        # Project-level files: anyone on the project team (and the admin) can see and add.
        registry.register(
            Project,
            view=lambda user, p: visible_projects(user).filter(pk=p.pk).exists(),
            attach=lambda user, p: visible_projects(user).filter(pk=p.pk).exists(),
        )
