// Resumable multi-file uploads straight to object storage (S3 multipart).
// Parts that fail are retried; Golden Retriever resumes after a reload or a dropped connection.
import { Uppy, Dashboard, AwsS3, GoldenRetriever } from "https://cdn.jsdelivr.net/npm/uppy@5.2.4/dist/uppy.min.mjs";

const csrf = () => (document.cookie.match(/(?:^|; )csrftoken=([^;]+)/) || [])[1] || "";

async function call(url, body) {
  const opts = { credentials: "same-origin", headers: { "X-CSRFToken": csrf() } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(url, opts);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Server error ${r.status}`);
  return data;
}

for (const btn of document.querySelectorAll("[data-uploader]")) {
  const api = btn.dataset.api;
  const base = { parent: btn.dataset.parent, parent_id: btn.dataset.parentId, file_id: btn.dataset.fileId || null,
                 tag: btn.dataset.tag || "" };
  const uppy = new Uppy({
    id: `up-${base.parent}-${base.parent_id}-${base.file_id || "new"}-${base.tag}`,
    restrictions: { maxFileSize: Number(btn.dataset.max), maxNumberOfFiles: base.file_id ? 1 : null },
  })
    .use(Dashboard, {
      closeModalOnClickOutside: true,
      proudlyDisplayPoweredByUppy: false,
      showProgressDetails: true,
      note: base.file_id
        ? "Choose the new version of this file."
        : "Photos, videos, PDF, Excel, Word, CAD, CorelDRAW (CDR) and more. Up to 2 GB each.",
    })
    .use(GoldenRetriever, { serviceWorker: false })
    .use(AwsS3, {
      shouldUseMultipart: () => true,
      getChunkSize: () => Number(btn.dataset.chunk),
      createMultipartUpload: (file) => call(api + "start/", { ...base, name: file.name, size: file.size }),
      signPart: (file, { key, uploadId, partNumber }) =>
        call(api + "sign/?" + new URLSearchParams({ key, uploadId, partNumber })),
      listParts: (file, { key, uploadId }) => call(api + "parts/?" + new URLSearchParams({ key, uploadId })),
      abortMultipartUpload: (file, { key, uploadId }) => call(api + "abort/", { key, uploadId }),
      async completeMultipartUpload(file, { key, uploadId, parts }) {
        let res = await call(api + "complete/", { key, uploadId, parts });
        if (res.conflict) {
          const asVersion = window.confirm(
            `A file named "${res.existing}" is already here.\n\nOK: save as a new version of it\nCancel: keep both as separate files`
          );
          res = await call(api + "resolve/", { pending: res.pending, mode: asVersion ? "version" : "separate" });
        }
        return { location: res.location };
      },
    });

  btn.addEventListener("click", () => uppy.getPlugin("Dashboard").openModal());
  let changed = false;
  uppy.on("upload-success", () => { changed = true; });
  uppy.on("complete", (result) => {
    if (result.successful?.length && !result.failed?.length) setTimeout(() => location.reload(), 700);
  });
  uppy.on("dashboard:modal-closed", () => { if (changed) location.reload(); });
}
