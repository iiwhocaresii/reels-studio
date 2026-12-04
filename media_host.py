"""Temporary public hosting: the Reel cover (COVER_MODE=grid) and, when MEDIA_HOST != resumable, the video.

The Graph API only takes the cover as a public URL (cover_url), and the video too unless it is uploaded straight
to Meta (the default "resumable" mode). The cover goes to Facebook itself first: an unpublished, temporary photo
on the Page linked to the Instagram account. Meta reads its own CDN reliably; the free hosts below are the
fallback (Meta now and then can't read them: "the image could not be processed", code 36001).
"""

from pathlib import Path

import requests

import config

LITTERBOX_API = "https://litterbox.catbox.moe/resources/internals/api.php"
UGUU_API = "https://uguu.se/upload"  # files kept ~3 h
TMPFILES_API = "https://tmpfiles.org/api/v1/upload"  # files kept 60 min
UA = {"User-Agent": "Mozilla/5.0 (compatible; ReelsStudio/1.0)"}


def upload_litterbox(path: Path, expire: str = "1h", mimetype: str = "video/mp4") -> str:
    """Free anonymous hosting; the file deletes itself after 1/12/24/72 h."""
    with path.open("rb") as fh:
        resp = requests.post(
            LITTERBOX_API,
            data={"reqtype": "fileupload", "time": expire},
            files={"fileToUpload": (path.name, fh, mimetype)},
            headers=UA,
            timeout=600,
        )
    resp.raise_for_status()
    url = resp.text.strip()
    if not url.startswith("https://"):
        raise RuntimeError(f"Litterbox returned an unexpected response: {url[:200]}")
    return url


def upload_uguu(path: Path, mimetype: str) -> str:
    with path.open("rb") as fh:
        resp = requests.post(UGUU_API, files={"files[]": (path.name, fh, mimetype)}, headers=UA, timeout=600)
    resp.raise_for_status()
    url = resp.json()["files"][0]["url"]
    if not url.startswith("https://"):
        raise RuntimeError(f"Uguu returned an unexpected response: {url[:200]}")
    return url


def upload_tmpfiles(path: Path, mimetype: str) -> str:
    with path.open("rb") as fh:
        resp = requests.post(TMPFILES_API, files={"file": (path.name, fh, mimetype)}, headers=UA, timeout=600)
    resp.raise_for_status()
    url = resp.json()["data"]["url"].replace("http://", "https://")
    # The returned link is an HTML page; /dl/ is the file itself.
    return url.replace("https://tmpfiles.org/", "https://tmpfiles.org/dl/", 1)


def upload_temporary(path: Path, mimetype: str) -> str:
    """Public URL for about an hour, trying several free hosts (one may block GitHub's servers)."""
    errors = []
    for name, upload in (
        ("Litterbox", lambda: upload_litterbox(path, "1h", mimetype)),
        ("Uguu", lambda: upload_uguu(path, mimetype)),
        ("tmpfiles.org", lambda: upload_tmpfiles(path, mimetype)),
    ):
        try:
            url = upload()
            verify_public_url(url)
            return url
        except Exception as exc:  # noqa: BLE001 – try the next host
            errors.append(f"{name}: {exc}")
    raise RuntimeError("; ".join(errors))


def upload_meta_photo(path: Path) -> str:
    """Hosts an image on Facebook: an unpublished, temporary photo on the Page linked to the Instagram account.

    It never shows on the Page and Facebook deletes it by itself. Needs a Page and pages_manage_posts on the
    token (the same as "Also post on Facebook"); without them the caller falls back to the free hosts.
    """
    import facebook_page

    page = facebook_page.find_page(config.require("GRAPH_API_ACCESS_TOKEN"), config.require("GRAPH_API_ACCOUNT_ID"))
    base = f"https://{config.GRAPH_API_HOST}/{config.GRAPH_API_VERSION}"
    with path.open("rb") as fh:
        resp = requests.post(
            f"{base}/{page['id']}/photos",
            data={"published": "false", "temporary": "true", "access_token": page["access_token"]},
            files={"source": (path.name, fh, "image/jpeg")},
            timeout=120,
        )
    try:
        payload = resp.json()
    except ValueError:
        payload = {"error": {"message": resp.text[:300]}}
    if not resp.ok or "error" in payload or not payload.get("id"):
        err = payload.get("error", payload)
        raise RuntimeError(f"Graph API {resp.status_code} (code {err.get('code')}): {err.get('message') or payload}")
    resp = requests.get(f"{base}/{payload['id']}", params={"fields": "images", "access_token": page["access_token"]}, timeout=60)
    images = resp.json().get("images") or [] if resp.ok else []
    if not images:
        raise RuntimeError(f"photo {payload['id']} has no image URL ({resp.text[:200]})")
    url = max(images, key=lambda i: i.get("width", 0))["source"]
    verify_public_url(url)
    return url


def host_cover(path: Path) -> str:
    """Public URL of the Reel cover for about an hour: Facebook first (Meta reads its own CDN), then the free hosts."""
    try:
        url = upload_meta_photo(path)
        print("🖼️  Cover hosted on Facebook (unpublished temporary photo on the linked Page)")
        return url
    except Exception as exc:  # noqa: BLE001 – no Page / no permission / API hiccup: the free hosts still work
        print(f"ℹ️  Facebook could not host the cover ({str(exc)[:200]}), trying the free hosts.")
    return upload_temporary(path, "image/jpeg")


def upload_s3(path: Path, expires_seconds: int = 3600) -> str:
    """Cloudflare R2 / AWS S3: uploads the file and returns a presigned URL valid for 1 h."""
    try:
        import boto3
    except ImportError as exc:
        raise SystemExit("❌ MEDIA_HOST=s3 needs boto3 (pip install boto3).") from exc

    bucket = config.require("S3_BUCKET")
    key = f"reels/{path.name}"
    s3 = boto3.client(
        "s3",
        endpoint_url=config.env("S3_ENDPOINT_URL") or None,  # R2: https://<account>.r2.cloudflarestorage.com
        aws_access_key_id=config.require("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=config.require("S3_SECRET_ACCESS_KEY"),
        region_name=config.env("S3_REGION", "auto"),
    )
    s3.upload_file(str(path), bucket, key, ExtraArgs={"ContentType": "video/mp4"})
    return s3.generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=expires_seconds
    )


def verify_public_url(url: str) -> None:
    """Checks that the URL really is publicly reachable (the way Meta will see it)."""
    resp = requests.get(url, stream=True, timeout=60, headers={"Range": "bytes=0-1023", **UA})
    resp.close()
    if resp.status_code not in (200, 206):
        raise RuntimeError(f"Temporary URL is not reachable (HTTP {resp.status_code}): {url}")


def upload_public(path: Path) -> str:
    if config.MEDIA_HOST == "litterbox":
        url = upload_litterbox(path)
    elif config.MEDIA_HOST == "s3":
        url = upload_s3(path)
    else:
        raise ValueError(f"Unknown MEDIA_HOST: {config.MEDIA_HOST}")
    verify_public_url(url)
    return url
