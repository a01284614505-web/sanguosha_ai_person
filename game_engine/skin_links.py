"""Bounded opt-in import from public GitHub image links only."""
import re
from urllib.parse import quote, unquote, urlsplit

import httpx

from .http_client import make_client
from .skin_store import MAX_UPLOAD_BYTES, SkinError, sniff_image

RAW_HOST = "raw.githubusercontent.com"
WEB_HOST = "github.com"
SLUG = re.compile(r"^[A-Za-z0-9_.-]+$")
SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


def normalize_image_link(value):
    """Never pass arbitrary hosts, credentials, redirects or query tokens to HTTP."""
    if not isinstance(value, str) or not (1 <= len(value) <= 1800):
        raise SkinError("请粘贴 GitHub 上的 PNG、JPEG 或 WebP 图片链接。")
    try:
        url = urlsplit(value.strip())
        parts = unquote(url.path).split("/")[1:]
        if (url.scheme != "https" or url.netloc.lower() not in {RAW_HOST, WEB_HOST}
                or url.query not in {"", "raw=1", "raw=true"} or url.fragment):
            raise ValueError()
        if url.netloc.lower() == WEB_HOST:
            if len(parts) < 5 or parts[2] != "blob":
                raise ValueError()
            parts = parts[:2] + parts[3:]
        if (len(parts) < 4 or not all(SLUG.fullmatch(p) for p in parts[:2])
                or not all(p and p not in {".", ".."} and "\\" not in p
                           and not any(ord(c) < 32 for c in p) for p in parts)
                or not parts[-1].lower().endswith(SUFFIXES)):
            raise ValueError()
    except ValueError as exc:
        raise SkinError("只接受公开的 GitHub 图片页面或 raw 图片链接，不接受带账号或令牌的链接。") from exc
    return f"https://{RAW_HOST}/" + "/".join(quote(p, safe="-._~") for p in parts), parts[-1]


def read_image_link(value, *, client=None):
    url, label = normalize_image_link(value)
    if client is None:
        with make_client(timeout=8, follow_redirects=False) as transport:
            return read_image_link(value, client=transport)
    try:
        with client.stream("GET", url, follow_redirects=False,
                           headers={"Accept": "image/png, image/jpeg, image/webp",
                                    "Accept-Encoding": "identity"}) as response:
            if response.status_code != 200:
                raise SkinError("没能读取这张图。请确认链接公开、是原图，并检查 GitHub 网络。", 502)
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise SkinError("图片返回了不支持的压缩格式。", 502)
            length = response.headers.get("Content-Length", "")
            if length.isdigit() and int(length) > MAX_UPLOAD_BYTES:
                raise SkinError("图片超过 2 MiB。", 413)
            data = bytearray()
            for chunk in response.iter_raw(chunk_size=65536):
                if len(data) + len(chunk) > MAX_UPLOAD_BYTES:
                    raise SkinError("图片超过 2 MiB。", 413)
                data.extend(chunk)
    except httpx.HTTPError as exc:
        raise SkinError("没能连接 GitHub。请检查当前游戏设备的网络。", 502) from exc
    mime, _, _ = sniff_image(data)
    return bytes(data), mime, label.rsplit(".", 1)[0]
