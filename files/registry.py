"""Which records can carry files, and who may see / add files on them.

Files inherit permissions from their record: each app registers its models here with
`view(user, obj)` and `attach(user, obj)` rules. Unregistered models cannot hold files.
"""
_RULES = {}


def label(model_or_obj):
    return model_or_obj._meta.label_lower


def register(model, view, attach):
    _RULES[label(model)] = {"view": view, "attach": attach}


def is_attachable(obj):
    return label(obj) in _RULES


def can_view(user, obj):
    return obj is not None and is_attachable(obj) and _RULES[label(obj)]["view"](user, obj)


def can_attach(user, obj):
    return obj is not None and is_attachable(obj) and _RULES[label(obj)]["attach"](user, obj)
