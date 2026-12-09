import os
from io import BytesIO
from pathlib import Path, PurePosixPath
from uuid import uuid4

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError
from flask import current_app


class FileStorageUnavailableError(RuntimeError):
    pass


def make_storage_key(user_id, extension):
    return f"{user_id}/{uuid4().hex}{extension}"


def _resolve_storage_path(storage_key):
    relative_path = PurePosixPath(storage_key)
    if relative_path.is_absolute() or any(part in ("", ".", "..") for part in relative_path.parts):
        raise ValueError("Invalid document storage key.")

    root = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    path = root.joinpath(*relative_path.parts).resolve()
    if root not in path.parents:
        raise ValueError("Invalid document storage key.")
    return path


def _s3_client():
    settings = (
        current_app.config.get("AWS_ACCESS_KEY_ID"),
        current_app.config.get("AWS_SECRET_ACCESS_KEY"),
        current_app.config.get("AWS_ENDPOINT_URL_S3"),
        current_app.config.get("AWS_REGION"),
    )
    if not all(settings):
        raise FileStorageUnavailableError(
            "Neon Object Storage is not configured. Set its AWS_* environment variables."
        )
    return boto3.client(
        "s3",
        endpoint_url=settings[2],
        region_name=settings[3],
        aws_access_key_id=settings[0],
        aws_secret_access_key=settings[1],
        config=BotoConfig(s3={"addressing_style": "path"}),
    )


def save_upload(storage_key, content, content_type):
    backend = current_app.config["FILE_STORAGE_BACKEND"]
    if backend == "s3":
        try:
            _s3_client().put_object(
                Bucket=current_app.config["DOCUVISION_STORAGE_BUCKET"],
                Key=storage_key,
                Body=content,
                ContentType=content_type,
            )
        except (BotoCoreError, ClientError) as error:
            raise FileStorageUnavailableError(
                "The document could not be saved to object storage."
            ) from error
        return
    if backend != "local":
        raise FileStorageUnavailableError("FILE_STORAGE_BACKEND must be 'local' or 's3'.")

    path = _resolve_storage_path(storage_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(f".{uuid4().hex}.tmp")
    try:
        with temporary_path.open("xb") as stored_file:
            stored_file.write(content)
        os.replace(temporary_path, path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def open_upload(storage_key):
    backend = current_app.config["FILE_STORAGE_BACKEND"]
    if backend == "s3":
        try:
            response = _s3_client().get_object(
                Bucket=current_app.config["DOCUVISION_STORAGE_BUCKET"],
                Key=storage_key,
            )
        except ClientError as error:
            if error.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise FileNotFoundError(storage_key) from error
            raise FileStorageUnavailableError(
                "The stored document could not be retrieved."
            ) from error
        except BotoCoreError as error:
            raise FileStorageUnavailableError(
                "The stored document could not be retrieved."
            ) from error
        return BytesIO(response["Body"].read())

    if backend != "local":
        raise FileStorageUnavailableError("FILE_STORAGE_BACKEND must be 'local' or 's3'.")
    return _resolve_storage_path(storage_key).open("rb")


def delete_upload(storage_key):
    backend = current_app.config["FILE_STORAGE_BACKEND"]
    if backend == "s3":
        try:
            _s3_client().delete_object(
                Bucket=current_app.config["DOCUVISION_STORAGE_BUCKET"],
                Key=storage_key,
            )
        except (BotoCoreError, ClientError) as error:
            raise FileStorageUnavailableError(
                "The stored document could not be deleted."
            ) from error
        return

    if backend != "local":
        raise FileStorageUnavailableError("FILE_STORAGE_BACKEND must be 'local' or 's3'.")

    path = _resolve_storage_path(storage_key)
    try:
        path.unlink()
    except FileNotFoundError:
        return
