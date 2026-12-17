# Storage Migration Guide — Private Object Storage (S3 / Cloudflare R2 / SeaweedFS)

This guide explains how to transition uploaded and generated resume documents from local `.private_storage/` to private S3-compatible object storage without losing or overwriting existing files or database records.

---

## 1. Architecture Overview

`ObjectStorageService` (`backend/app/services/storage_service.py`) automatically selects its backend based on environment variables:
- **S3 / R2 / SeaweedFS Mode:** Active when both `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY` are non-empty. Uses `boto3` with `s3v4` signatures and private bucket access only.
- **Local Fallback Mode:** Active when `S3_ACCESS_KEY_ID` or `S3_SECRET_ACCESS_KEY` is empty. Reads/writes under `backend/.private_storage/`.

Database records in `resume_versions.storage_path` store relative object keys (for example `resumes/<user_id>/<uuid>_resume.pdf`), which are identical across local `.private_storage/` and S3/R2 buckets.

---

## 2. Environment Variables

```env
S3_ENDPOINT_URL=https://<account-id>.r2.cloudflarestorage.com   # Leave empty for AWS S3; http://localhost:9000 for local SeaweedFS
S3_ACCESS_KEY_ID=<your-access-key-id>
S3_SECRET_ACCESS_KEY=<your-secret-access-key>
S3_BUCKET_NAME=career-agent-private
S3_REGION=auto                                                   # Use us-east-1 (or your bucket region) for AWS S3 / SeaweedFS
```

### Bucket Security Requirements
1. **Block all public access** on the bucket (`BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, `RestrictPublicBuckets`).
2. **Never set public-read ACLs** on objects.
3. Configure **CORS** on the bucket only if the browser fetches presigned URLs directly from S3/R2 (allowing `GET` from your frontend origin).
4. Enable **server-side encryption (SSE-S3 or SSE-KMS)** and **bucket versioning** in production.

---

## 3. Non-Destructive Migration Procedure

Existing files in `backend/.private_storage/` are **never deleted** by the application or migration process.

### Option A: Using AWS CLI (AWS S3 / SeaweedFS / R2)
1. Ensure the private bucket exists (`career-agent-private`).
2. Perform a dry-run sync from `backend/.private_storage/` preserving object keys:
   ```bash
   aws s3 sync backend/.private_storage/ s3://career-agent-private/ --dryrun
   ```
3. Run the actual sync (add `--endpoint-url <your-endpoint>` for R2 or SeaweedFS):
   ```bash
   aws s3 sync backend/.private_storage/ s3://career-agent-private/
   ```
4. Verify object count and sample keys match `SELECT COUNT(*), MIN(storage_path) FROM resume_versions;`.
5. Set `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET_NAME`, `S3_REGION`, and `S3_ENDPOINT_URL` in `backend/.env` and restart the backend workers.
6. Test `GET /api/v1/resumes/{version_id}/download-url` (returns `mode: "s3_presigned"` with a 300-second signed URL) and verify the downloaded bytes match.
7. Retain `backend/.private_storage/` as a read-only backup until the retention window passes; do **not** delete it during cutover.

---

## 4. Rollback Procedure

If an S3 outage or misconfiguration occurs after cutover:
1. Ensure any newly uploaded S3 objects are synced back to `.private_storage/` if needed (`aws s3 sync s3://career-agent-private/ backend/.private_storage/`).
2. Clear `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY` in `backend/.env`.
3. Restart backend workers — `ObjectStorageService` falls back to `.private_storage/` and `GET /api/v1/resumes/{version_id}/download-url` returns `mode: "server_authenticated"`.
