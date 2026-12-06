import httpx
import pytest

from game_engine.skin_links import normalize_image_link, read_image_link
from game_engine.skin_store import MAX_UPLOAD_BYTES, SkinError
from tests.skin_fixtures import png


def test_imports_public_github_blob_after_normalizing():
    calls = []
    def send(request):
        calls.append(str(request.url))
        return httpx.Response(200, stream=httpx.ByteStream(png()))
    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        assert read_image_link("https://github.com/fan/cards/blob/main/preview.png?raw=true",
                               client=client) == (png(), "image/png", "preview")
    assert calls == ["https://raw.githubusercontent.com/fan/cards/main/preview.png"]


@pytest.mark.parametrize("url", [
    "http://raw.githubusercontent.com/a/b/main/x.png",
    "https://localhost/a/b/main/x.png",
    "https://raw.githubusercontent.com.evil.test/a/b/main/x.png",
    "https://user@raw.githubusercontent.com/a/b/main/x.png",
    "https://raw.githubusercontent.com/a/b/main/../../x.png",
    "https://raw.githubusercontent.com/a/b/main/x.png?token=secret",
    "https://raw.githubusercontent.com/a/b/main/x.svg",
    "https://github.com/a/b/tree/main/x.png",
])
def test_rejects_unsupported_links_before_any_http_call(url):
    with pytest.raises(SkinError):
        normalize_image_link(url)


def test_rejects_redirect_and_oversize():
    uri = "https://raw.githubusercontent.com/a/b/main/x.png"
    for code, headers, expected in [
        (302, {"Location": "https://other.example/x.png"}, 502),
        (200, {"Content-Length": str(MAX_UPLOAD_BYTES+1)}, 413),
    ]:
        def send(request):
            assert str(request.url) == uri
            return httpx.Response(code, headers=headers, stream=httpx.ByteStream(png()))
        with httpx.Client(transport=httpx.MockTransport(send), follow_redirects=True) as client:
            with pytest.raises(SkinError) as err:
                read_image_link(uri, client=client)
        assert err.value.status == expected
