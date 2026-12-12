"""Thin wrapper over the S3 API. Files never pass through the web server on upload."""
from functools import cache
from urllib.parse import quote

import boto3
from botocore.config import Config
from django.conf import settings

_CFG = Config(signature_version="s3v4", s3={"addressing_style": "path"}, retries={"max_attempts": 3})


@cache
def client(public=False):
    return boto3.client(
        "s3",
        endpoint_url=settings.S3_PUBLIC_ENDPOINT_URL if public else settings.S3_ENDPOINT_URL,
        aws_access_key_id=settings.S3_ACCESS_KEY,
        aws_secret_access_key=settings.S3_SECRET_KEY,
        region_name=settings.S3_REGION,
        config=_CFG,
    )


def bucket():
    return settings.S3_BUCKET


def ensure_bucket():
    s3 = client()
    try:
        s3.head_bucket(Bucket=bucket())
        return False
    except s3.exceptions.ClientError:
        s3.create_bucket(Bucket=bucket())
        return True


def start_multipart(key, content_type):
    return client().create_multipart_upload(Bucket=bucket(), Key=key, ContentType=content_type)["UploadId"]


def sign_part(key, upload_id, part_number):
    return client(public=True).generate_presigned_url(
        "upload_part",
        Params={"Bucket": bucket(), "Key": key, "UploadId": upload_id, "PartNumber": part_number},
        ExpiresIn=3600,
    )


def list_parts(key, upload_id):
    parts, marker = [], 0
    while True:
        r = client().list_parts(Bucket=bucket(), Key=key, UploadId=upload_id, PartNumberMarker=marker)
        parts += [{"PartNumber": p["PartNumber"], "ETag": p["ETag"], "Size": p["Size"]} for p in r.get("Parts", [])]
        if not r.get("IsTruncated"):
            return parts
        marker = r["NextPartNumberMarker"]


def complete_multipart(key, upload_id, parts):
    client().complete_multipart_upload(
        Bucket=bucket(), Key=key, UploadId=upload_id,
        MultipartUpload={"Parts": [{"PartNumber": int(p["PartNumber"]), "ETag": p["ETag"]} for p in parts]},
    )


def abort_multipart(key, upload_id):
    client().abort_multipart_upload(Bucket=bucket(), Key=key, UploadId=upload_id)


def size_of(key):
    return client().head_object(Bucket=bucket(), Key=key)["ContentLength"]


def delete(key):
    client().delete_object(Bucket=bucket(), Key=key)


def download(key, path):
    client().download_file(bucket(), key, str(path))


def upload(path, key, content_type):
    client().upload_file(str(path), bucket(), key, ExtraArgs={"ContentType": content_type})


def read(key, max_bytes=20 * 1024**2):
    body = client().get_object(Bucket=bucket(), Key=key)["Body"]
    return body.read(max_bytes)


def link(key, filename, content_type, inline=False):
    """Expiring link. Downloads are forced to 'attachment' so nothing runs in the browser."""
    ascii_name = filename.encode("ascii", "ignore").decode().replace('"', "") or "file"
    disposition = f"{'inline' if inline else 'attachment'}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
    return client(public=True).generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket(), "Key": key, "ResponseContentDisposition": disposition,
                "ResponseContentType": content_type},
        ExpiresIn=settings.FILE_LINK_SECONDS,
    )
