"""Optional: the same Reel also on the Facebook Page linked to the Instagram account (FACEBOOK_REELS=on).

The Instagram API has no "also share to Facebook" switch, so the video is uploaded to the Page separately
(Graph API video_reels: start → upload → finish). The Page is found by itself: the Page whose
instagram_business_account is GRAPH_API_ACCOUNT_ID. The System User token needs pages_manage_posts
(plus pages_show_list and pages_read_engagement, which it already has).

Never raises into the Instagram flow: main.py calls it after the Instagram Reel is out and only prints a warning on failure.
"""

import time
from pathlib import Path

import requests

import config


class PageError(RuntimeError):
    pass


def _base() -> str:
    return f"https://{config.GRAPH_API_HOST}/{config.GRAPH_API_VERSION}"


def _call(method: str, path: str, **params) -> dict:
    url = f"{_base()}/{path.lstrip('/')}"
    resp = (requests.get(url, params=params, timeout=60) if method == "GET"
            else requests.post(url, data=params, timeout=120))
    try:
        payload = resp.json()
    except ValueError:
        payload = {"error": {"message": resp.text[:300]}}
    if not resp.ok or "error" in payload:
        err = payload.get("error", payload)
        raise PageError(f"Graph API {resp.status_code} (code {err.get('code')}): {err.get('message') or payload}")
    return payload


def find_page(user_token: str, ig_account_id: str) -> dict:
    """The Facebook Page linked to the Instagram account: {id, name, access_token}."""
    params = {"fields": "id,name,access_token,instagram_business_account", "limit": 100, "access_token": user_token}
    pages = []
    while True:
        resp = _call("GET", "me/accounts", **params)
        pages += resp.get("data", [])
        after = resp.get("paging", {}).get("cursors", {}).get("after")
        if not after or "next" not in resp.get("paging", {}):
            break
        params["after"] = after
    for p in pages:
        if (p.get("instagram_business_account") or {}).get("id") == str(ig_account_id):
            if not p.get("access_token"):
                raise PageError(f"No Page token for “{p.get('name')}” – give the System User full control of the Page.")
            return p
    names = ", ".join(p.get("name", "?") for p in pages) or "none"
    raise PageError(f"No Facebook Page linked to Instagram account {ig_account_id} is assigned to this token (Pages: {names}).")


def publish_page_reel(page: dict, video_path: Path, description: str, timeout: int = 600) -> str:
    """Uploads and publishes a Reel on the Page. Returns the Facebook video id."""
    token, page_id = page["access_token"], page["id"]
    start = _call("POST", f"{page_id}/video_reels", upload_phase="start", access_token=token)
    video_id = start["video_id"]
    upload_url = start.get("upload_url") or f"https://rupload.facebook.com/video-upload/{config.GRAPH_API_VERSION}/{video_id}"
    size = video_path.stat().st_size
    with video_path.open("rb") as fh:
        resp = requests.post(upload_url, data=fh, timeout=900,
                             headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)})
    if not resp.ok or not (resp.json() if resp.content else {}).get("success", False):
        raise PageError(f"Facebook upload failed (HTTP {resp.status_code}): {resp.text[:300]}")
    _call("POST", f"{page_id}/video_reels", upload_phase="finish", video_id=video_id,
          video_state="PUBLISHED", description=description, access_token=token)
    # Facebook processes and publishes on its side; wait a while so the log says whether it went through.
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = _call("GET", video_id, fields="status", access_token=token).get("status", {})
        video, publishing = st.get("video_status"), (st.get("publishing_phase") or {}).get("status")
        if video == "error" or publishing == "error":
            raise PageError(f"Facebook could not process the Reel: {st}")
        if publishing == "complete" or (video == "ready" and not publishing):
            return video_id
        time.sleep(15)
    print("   ⏳ Facebook is still processing the Reel; it will appear on the Page when done.")
    return video_id


def share(video_path: Path, description: str) -> dict | None:
    """FACEBOOK_REELS=on: posts the Reel on the linked Page. Returns {video_id, url, page} or None; never raises."""
    if not config.FACEBOOK_REELS:
        return None
    try:
        page = find_page(config.require("GRAPH_API_ACCESS_TOKEN"), config.require("GRAPH_API_ACCOUNT_ID"))
        print(f"📘 Facebook Page “{page.get('name')}”: uploading the same Reel…")
        video_id = publish_page_reel(page, video_path, description)
        url = f"https://www.facebook.com/reel/{video_id}"
        print(f"📘 Facebook Reel published: {url}")
        config.gh_summary(f"### 📘 Facebook Reel\n{url} · Page {page.get('name')}")
        return {"video_id": video_id, "url": url, "page": page.get("name", "")}
    except Exception as exc:  # noqa: BLE001 – Instagram is already published; Facebook must never fail the run
        msg = str(exc)[:400]
        hint = " (the token needs pages_manage_posts)" if "pages_manage_posts" in msg or "(#200)" in msg or "code 200" in msg or "code 10)" in msg else ""
        print(f"::warning title=Facebook Reel not posted::{msg}{hint}")
        config.gh_summary(f"### ⚠️ Facebook Reel not posted\n{msg}{hint}")
        return None
