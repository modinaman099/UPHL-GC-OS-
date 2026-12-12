import mimetypes
from pathlib import PurePath

IMAGE, VIDEO, PDF, SHEET, DOC, CAD, DESIGN, OTHER = "image", "video", "pdf", "sheet", "doc", "cad", "design", "other"

_EXT = {
    IMAGE: {"jpg", "jpeg", "png", "gif", "webp", "bmp", "svg"},
    VIDEO: {"mp4", "mov", "m4v", "webm"},
    PDF: {"pdf"},
    SHEET: {"xlsx", "xlsm", "csv"},
    DOC: {"doc", "docx", "odt", "rtf", "ppt", "pptx", "odp", "xls", "ods"},
    CAD: {"dxf", "dwg"},
    # CorelDRAW. Shared like any file; no preview (no free tool here reads them), download to open.
    DESIGN: {"cdr", "cdt", "cmx"},
}
# Kinds whose preview is made by the worker (others show the original, or download only).
CONVERTED = {SHEET, DOC, CAD}
ICONS = {IMAGE: "image", VIDEO: "camera-video", PDF: "file-earmark-pdf", SHEET: "file-earmark-spreadsheet",
         DOC: "file-earmark-word", CAD: "rulers", DESIGN: "palette", OTHER: "file-earmark"}


def ext(name):
    return PurePath(name).suffix.lower().lstrip(".")


def kind_of(name):
    e = ext(name)
    return next((k for k, exts in _EXT.items() if e in exts), OTHER)


def mime_of(name):
    # Decided by us from the extension, never trusted from the browser.
    return mimetypes.guess_type(name)[0] or "application/octet-stream"
