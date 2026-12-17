"""Private S3 / Cloudflare R2 / MinIO object storage abstraction with local fallback."""

from pathlib import Path

from app.core.config import Settings, get_settings


class ObjectStorageService:
    """Stores private user documents in S3/R2/MinIO with presigned URLs, or local fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._cfg = settings or get_settings()

    @property
    def uses_s3(self) -> bool:
        return bool(self._cfg.s3_access_key_id and self._cfg.s3_secret_access_key)

    def _s3_client(self):
        import boto3
        from botocore.config import Config as BotoConfig

        kwargs: dict = {
            "service_name": "s3",
            "aws_access_key_id": self._cfg.s3_access_key_id,
            "aws_secret_access_key": self._cfg.s3_secret_access_key,
            "region_name": self._cfg.s3_region,
            "config": BotoConfig(signature_version="s3v4"),
        }
        if self._cfg.s3_endpoint_url:
            kwargs["endpoint_url"] = self._cfg.s3_endpoint_url
        return boto3.client(**kwargs)

    def ensure_private_bucket(self) -> None:
        """Create the private bucket if missing (never sets public ACL)."""
        if not self.uses_s3:
            return
        client = self._s3_client()
        try:
            client.head_bucket(Bucket=self._cfg.s3_bucket_name)
        except Exception:
            client.create_bucket(Bucket=self._cfg.s3_bucket_name)

    def put_private_bytes(self, object_key: str, raw_bytes: bytes, content_type: str) -> None:
        """Store raw bytes privately in S3/R2 or local .private_storage fallback."""
        if self.uses_s3:
            self.ensure_private_bucket()
            self._s3_client().put_object(
                Bucket=self._cfg.s3_bucket_name,
                Key=object_key,
                Body=raw_bytes,
                ContentType=content_type,
            )
            return

        root = Path(__file__).resolve().parents[2] / ".private_storage"
        target = root / object_key
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw_bytes)

    def get_private_bytes(self, object_key: str) -> bytes:
        """Read private object bytes (used for server-side processing/download)."""
        if self.uses_s3:
            resp = self._s3_client().get_object(
                Bucket=self._cfg.s3_bucket_name,
                Key=object_key,
            )
            return resp["Body"].read()

        root = Path(__file__).resolve().parents[2] / ".private_storage"
        return (root / object_key).read_bytes()

    def generate_presigned_download_url(
        self, object_key: str, expires_in_seconds: int = 300
    ) -> str:
        """Generate a short-lived presigned GET URL for private S3/R2 objects."""
        if not self.uses_s3:
            raise RuntimeError("Presigned URLs require S3-compatible object storage configuration.")
        return self._s3_client().generate_presigned_url(
            "get_object",
            Params={"Bucket": self._cfg.s3_bucket_name, "Key": object_key},
            ExpiresIn=expires_in_seconds,
        )

    def delete_private_object(self, object_key: str) -> None:
        """Permanently delete a private object from S3/R2 or local storage."""
        if self.uses_s3:
            self._s3_client().delete_object(Bucket=self._cfg.s3_bucket_name, Key=object_key)
            return

        root = Path(__file__).resolve().parents[2] / ".private_storage"
        target = root / object_key
        if target.exists() and target.is_file():
            target.unlink()

    def delete_user_prefix(self, user_id: str) -> None:
        """Permanently delete all private storage objects belonging to a user."""
        if self.uses_s3:
            client = self._s3_client()
            prefix = f"users/{user_id}/"
            paginator = client.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self._cfg.s3_bucket_name, Prefix=prefix):
                objects = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
                if objects:
                    client.delete_objects(
                        Bucket=self._cfg.s3_bucket_name,
                        Delete={"Objects": objects},
                    )
            return

        import shutil

        user_dir = Path(__file__).resolve().parents[2] / ".private_storage" / "users" / user_id
        if user_dir.exists() and user_dir.is_dir():
            shutil.rmtree(user_dir, ignore_errors=True)
