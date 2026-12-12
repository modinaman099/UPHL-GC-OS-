import io
import json
import unittest
import urllib.request

from core.testdata import load
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import ActivityLog, Project, User

from . import storage
from .models import FileVersion, PendingUpload, StoredFile
from .services import process_next_preview


def storage_up():
    try:
        storage.client().list_buckets()
        return True
    except Exception:
        return False


@unittest.skipUnless(storage_up(), "Object storage (MinIO) is not running")
@override_settings(S3_BUCKET="fitout-test")
class FileFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.office = Project.objects.get(name__startswith="Corporate")
        cls.store = Project.objects.get(name__startswith="Retail")

    def setUp(self):
        storage.ensure_bucket()
        self.login("pm")

    def login(self, username):
        self.client.force_login(User.objects.get(username=username))

    def post(self, name, body):
        return self.client.post(reverse(name), json.dumps(body), content_type="application/json")

    def upload(self, project, name, data, file_id=None, mode=None):
        """Drives the same API calls the browser uploader makes."""
        r = self.post("upload_start", {"parent": "core.project", "parent_id": project.pk,
                                       "name": name, "size": len(data), "file_id": file_id})
        if r.status_code != 200:
            return r
        key, upload_id = r.json()["key"], r.json()["uploadId"]
        url = self.client.get(reverse("upload_sign"), {"key": key, "uploadId": upload_id, "partNumber": 1}).json()["url"]
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method="PUT")) as resp:
            etag = resp.headers["ETag"]
        parts = self.client.get(reverse("upload_parts"), {"key": key, "uploadId": upload_id}).json()
        self.assertEqual(parts[0]["ETag"], etag)
        r = self.post("upload_complete", {"key": key, "uploadId": upload_id,
                                          "parts": [{"PartNumber": 1, "ETag": etag}]})
        if mode and r.json().get("conflict"):
            r = self.post("upload_resolve", {"pending": r.json()["pending"], "mode": mode})
        return r

    def test_upload_view_download(self):
        r = self.upload(self.office, "site-photo.jpg", b"\xff\xd8 fake jpeg")
        self.assertEqual(r.status_code, 200)
        f = StoredFile.on(self.office).get()
        v = f.latest
        self.assertEqual((f.name, v.number, v.size, v.mime, v.preview), ("site-photo.jpg", 1, 12, "image/jpeg", "original"))
        self.assertEqual(f.project, self.office)
        self.assertFalse(PendingUpload.objects.exists())
        self.assertContains(self.client.get(f.get_absolute_url()), "site-photo.jpg")
        link = self.client.get(reverse("version_download", args=[v.pk]))
        self.assertEqual(link.status_code, 302)
        self.assertIn("X-Amz-Expires=900", link["Location"])
        self.assertIn("attachment", urllib.parse.unquote(link["Location"]))
        self.assertTrue(ActivityLog.objects.filter(verb__startswith="downloaded").exists())

    def test_corel_draw_files_upload_and_download(self):
        r = self.upload(self.office, "logo.cdr", b"RIFF....CDRX fake corel")
        self.assertEqual(r.status_code, 200)
        v = StoredFile.on(self.office).get(name="logo.cdr").latest
        self.assertEqual((v.kind, v.preview), ("design", "none"))  # no preview: download to open
        self.assertContains(self.client.get(v.file.get_absolute_url()), "cannot be previewed")
        self.assertEqual(self.client.get(reverse("version_download", args=[v.pk])).status_code, 302)

    def test_same_name_never_overwrites(self):
        self.upload(self.office, "Layout.pdf", b"%PDF-1 v1")
        r = self.upload(self.office, "layout.pdf", b"%PDF-1 v2")
        self.assertTrue(r.json()["conflict"])  # the user is asked; nothing saved yet
        self.assertEqual(FileVersion.objects.count(), 1)
        self.post("upload_resolve", {"pending": r.json()["pending"], "mode": "version"})
        f = StoredFile.on(self.office).get()
        self.assertEqual([v.number for v in f.versions.all()], [2, 1])
        self.upload(self.office, "Layout.pdf", b"%PDF-1 v3", mode="separate")
        self.assertEqual(sorted(StoredFile.on(self.office).values_list("name", flat=True)), ["Layout (2).pdf", "Layout.pdf"])
        # explicit "upload new version" button
        self.upload(self.office, "Layout-rev-C.pdf", b"%PDF-1 v4", file_id=f.pk)
        self.assertEqual(f.versions.count(), 3)

    def test_permissions_follow_the_project(self):
        self.upload(self.office, "drawing.pdf", b"%PDF-1")
        f = StoredFile.on(self.office).get()
        self.login("architect")  # not on the store project
        self.assertEqual(self.upload(self.store, "x.pdf", b"%PDF").status_code, 403)
        self.login("designer")  # not on the store project either; office yes
        self.assertEqual(self.client.get(f.get_absolute_url()).status_code, 200)
        self.login("scout")  # on no project
        self.assertEqual(self.client.get(f.get_absolute_url()).status_code, 404)
        self.assertEqual(self.client.get(reverse("version_download", args=[f.latest.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("version_open", args=[f.latest.pk])).status_code, 404)

    def test_cannot_use_someone_elses_upload(self):
        r = self.post("upload_start", {"parent": "core.project", "parent_id": self.office.pk, "name": "a.txt", "size": 3})
        self.login("designer")
        q = {"key": r.json()["key"], "uploadId": r.json()["uploadId"], "partNumber": 1}
        self.assertEqual(self.client.get(reverse("upload_sign"), q).status_code, 404)

    def test_size_limits(self):
        with override_settings(FILE_MAX_BYTES=10):
            r = self.post("upload_start", {"parent": "core.project", "parent_id": self.office.pk, "name": "big.mp4", "size": 11})
            self.assertEqual(r.status_code, 400)
        self.assertEqual(self.post("upload_start", {"parent": "core.project", "parent_id": self.office.pk,
                                                    "name": "empty.txt", "size": 0}).status_code, 400)

    def test_unregistered_models_cannot_hold_files(self):
        r = self.post("upload_start", {"parent": "core.user", "parent_id": 1, "name": "a.txt", "size": 3})
        self.assertEqual(r.status_code, 404)

    def test_previews_made_by_worker(self):
        self.upload(self.office, "materials.csv", b"Item,Qty\nTiles,120\n")
        import ezdxf

        doc = ezdxf.new()
        doc.modelspace().add_line((0, 0), (1000, 500))
        buf = io.StringIO()
        doc.write(buf)
        self.upload(self.office, "plan.dxf", buf.getvalue().encode())
        self.assertEqual(FileVersion.objects.filter(preview="pending").count(), 2)
        while process_next_preview():
            pass
        csv_v = FileVersion.objects.get(original_name="materials.csv")
        self.assertEqual(csv_v.preview, "ready", csv_v.preview_error)
        self.assertContains(self.client.get(csv_v.file.get_absolute_url()), "<td title=\"Tiles\">Tiles</td>", html=False)
        dxf_v = FileVersion.objects.get(original_name="plan.dxf")
        self.assertEqual((dxf_v.preview, dxf_v.preview_mime), ("ready", "image/svg+xml"), dxf_v.preview_error)
        self.assertEqual(self.client.get(reverse("version_open", args=[dxf_v.pk]), {"preview": 1}).status_code, 302)

    def test_bad_file_marks_preview_failed(self):
        self.upload(self.office, "broken.xlsx", b"this is not a spreadsheet")
        process_next_preview()
        v = FileVersion.objects.get()
        self.assertEqual(v.preview, "failed")
        self.assertContains(self.client.get(v.file.get_absolute_url()), "You can still download it")

    def test_remove_hides_file_but_keeps_versions(self):
        self.upload(self.office, "old.pdf", b"%PDF")
        f = StoredFile.objects.get()
        self.login("designer")  # not the uploader
        self.assertEqual(self.client.post(reverse("file_remove", args=[f.pk])).status_code, 403)
        self.login("pm")
        self.client.post(reverse("file_remove", args=[f.pk]))
        self.assertFalse(StoredFile.on(self.office).exists())
        self.assertEqual(FileVersion.objects.count(), 1)
        self.assertEqual(self.client.get(f.get_absolute_url()).status_code, 404)
