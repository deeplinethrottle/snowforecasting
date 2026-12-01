"""Publish the day's Reel and Story to Instagram with the Instagram Graph API.

Instagram fetches the media itself from public URLs, so the files are served
from the dashboard's GitHub Pages site (<site>/social/...). Publishing is a
three-step dance per post: create a media container, wait until Instagram has
processed it, then publish it.

Needs (see docs/INSTAGRAM.md):
    IG_USER_ID        the Instagram professional account's user id
    IG_ACCESS_TOKEN   a token with instagram_business_content_publish
    IG_API_HOST       optional: graph.instagram.com (Instagram Login, default)
                      or graph.facebook.com (Facebook Login with a Page)
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import requests

API_VERSION = os.environ.get("IG_API_VERSION", "").strip() or "v23.0"


class InstagramError(RuntimeError):
    pass


@dataclass
class Instagram:
    user_id: str
    token: str
    host: str = "graph.instagram.com"
    poll_seconds: float = 10
    max_wait: float = 600

    @classmethod
    def from_env(cls) -> "Instagram | None":
        user, token = os.environ.get("IG_USER_ID", "").strip(), os.environ.get("IG_ACCESS_TOKEN", "").strip()
        if not user or not token:
            return None
        return cls(user, token, os.environ.get("IG_API_HOST", "").strip() or "graph.instagram.com")

    def _url(self, path: str) -> str:
        return f"https://{self.host}/{API_VERSION}/{path.lstrip('/')}"

    def _call(self, method: str, path: str, **params) -> dict:
        params["access_token"] = self.token
        r = requests.request(method, self._url(path), params=params if method == "GET" else None,
                             data=params if method != "GET" else None, timeout=60)
        try:
            body = r.json()
        except ValueError:
            body = {"raw": r.text[:300]}
        if r.status_code >= 400 or "error" in body:
            err = body.get("error", body)
            msg = err.get("message") if isinstance(err, dict) else err
            raise InstagramError(f"{method} {path}: HTTP {r.status_code}: {msg}")
        return body

    # -- reads ---------------------------------------------------------------

    def username(self) -> str:
        return self._call("GET", self.user_id, fields="username").get("username", "")

    def recent_captions(self, limit: int = 15) -> list[str]:
        data = self._call("GET", f"{self.user_id}/media", fields="caption,timestamp", limit=limit)
        return [m.get("caption") or "" for m in data.get("data", [])]

    def already_posted(self, marker: str) -> bool:
        return any(marker in c for c in self.recent_captions())

    # -- publishing ----------------------------------------------------------

    def _wait(self, container: str):
        waited = 0.0
        while True:
            status = self._call("GET", container, fields="status_code,status").get("status_code")
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                detail = self._call("GET", container, fields="status").get("status")
                raise InstagramError(f"Instagram could not process the media: {status} {detail or ''}".strip())
            if waited >= self.max_wait:
                raise InstagramError(f"Instagram still processing after {int(waited)} s (status {status})")
            time.sleep(self.poll_seconds)
            waited += self.poll_seconds

    def _publish(self, container: str) -> str:
        self._wait(container)
        return self._call("POST", f"{self.user_id}/media_publish", creation_id=container)["id"]

    def post_reel(self, video_url: str, caption: str, cover_url: str | None = None) -> str:
        params = {"media_type": "REELS", "video_url": video_url, "caption": caption, "share_to_feed": "true"}
        if cover_url:
            params["cover_url"] = cover_url
        container = self._call("POST", f"{self.user_id}/media", **params)["id"]
        return self._publish(container)

    def post_story(self, image_url: str) -> str:
        container = self._call("POST", f"{self.user_id}/media", media_type="STORIES", image_url=image_url)["id"]
        return self._publish(container)

    def refresh_token(self) -> tuple[str, int]:
        """Instagram Login tokens last 60 days; this returns a fresh one (token, seconds left)."""
        r = requests.get(f"https://graph.instagram.com/refresh_access_token",
                         params={"grant_type": "ig_refresh_token", "access_token": self.token}, timeout=30)
        body = r.json()
        if "access_token" not in body:
            raise InstagramError(f"token refresh failed: {body.get('error', body)}")
        return body["access_token"], int(body.get("expires_in", 0))
