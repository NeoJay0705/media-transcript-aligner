import pytest

from app.youtube import canonical_url, is_valid_video_id, parse_video_id

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        f"https://www.youtube.com/watch?v={VID}",
        f"http://www.youtube.com/watch?v={VID}",
        f"https://youtube.com/watch?v={VID}",
        f"https://m.youtube.com/watch?v={VID}",
        f"www.youtube.com/watch?v={VID}",
        f"youtube.com/watch?v={VID}",
        f"m.youtube.com/watch?v={VID}",
        f"https://www.youtube.com/watch?v={VID}&list=PLabc&index=3&t=42s",
        f"https://www.youtube.com/watch?list=PLabc&v={VID}",
        f"  https://www.youtube.com/watch?v={VID}  ",
        f"https://youtu.be/{VID}",
        f"http://youtu.be/{VID}",
        f"youtu.be/{VID}",
        f"https://youtu.be/{VID}?si=abcdef",
        f"https://youtu.be/{VID}?t=30",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://youtube.com/shorts/{VID}?feature=share",
        f"youtube.com/shorts/{VID}",
        f"https://www.youtube.com/live/{VID}",
        f"https://m.youtube.com/live/{VID}?si=xyz",
        f"youtube.com/live/{VID}",
        "https://youtu.be/-_-_-_-_-_-",
    ],
)
def test_accepted(url):
    expected = "-_-_-_-_-_-" if "-_-_" in url else VID
    assert parse_video_id(url) == expected


@pytest.mark.parametrize(
    "url",
    [
        f"https://youtube.com.evil.com/watch?v={VID}",
        f"https://notyoutube.com/watch?v={VID}",
        f"https://evil.com/watch?v={VID}",
        f"https://www.youtube.com.evil.com/watch?v={VID}",
        f"https://evil.com/youtube.com/watch?v={VID}",
        f"https://youtu.be.evil.com/{VID}",
        f"https://notyoutu.be/{VID}",
        f"https://user@evil.com/@www.youtube.com/watch?v={VID}",
        f"ftp://www.youtube.com/watch?v={VID}",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/watch?v=",
        "https://www.youtube.com/",
        "https://youtu.be/",
        "https://youtu.be",
        "https://www.youtube.com/shorts/",
        "https://www.youtube.com/live/",
        "https://www.youtube.com/watch?v=..",
        "https://youtu.be/..",
        "https://www.youtube.com/shorts/..",
        f"https://www.youtube.com/watch?v={VID[:10]}",
        f"https://www.youtube.com/watch?v={VID}x",
        f"https://youtu.be/{VID[:10]}",
        f"https://youtu.be/{VID}x",
        f"https://www.youtube.com/shorts/{VID}x",
        f"https://www.youtube.com/live/{VID[:10]}",
        f"https://www.youtube.com/watch?v={VID[:5]}/{VID[6:]}",
        f"https://youtu.be/{VID[:5]}/{VID[5:]}",
        f"https://youtu.be/{VID}/extra",
        "https://www.youtube.com/playlist?list=PLabcdefghijk",
        "https://www.youtube.com/playlist?list=PLabcdefghijk&v=" + VID,
        "",
        "   ",
        "not a url",
    ],
)
def test_rejected(url):
    with pytest.raises(ValueError):
        parse_video_id(url)


@pytest.mark.parametrize("s", [VID, "-_-_-_-_-_-", "AAAAAAAAAAA", "01234567890"])
def test_is_valid_video_id_true(s):
    assert is_valid_video_id(s)


@pytest.mark.parametrize(
    "s", ["", "..", VID[:10], VID + "x", "abc/defghij", "abc defghij", VID + "\n", "é" * 11]
)
def test_is_valid_video_id_false(s):
    assert not is_valid_video_id(s)


def test_canonical_url():
    assert canonical_url(VID) == f"https://www.youtube.com/watch?v={VID}"
