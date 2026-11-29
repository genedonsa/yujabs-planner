"""유튜브가 잠깐 막을 때(429·로봇 확인) 영상 자료 읽기가 버티는지."""
import urllib.error

from planner import collect

INFO = {"id": "abc", "title": "t", "channel": "c", "description": "설명란", "comment_count": 2,
        "comments": [{"parent": "root", "text": "좋아요", "like_count": 3}],
        "automatic_captions": {"ko": [{"ext": "json3", "url": "https://x/timedtext"}]}}


def _e429():
    return urllib.error.HTTPError("https://x", 429, "Too Many Requests", {}, None)


class FakeYDL:
    calls = []
    page_fail = 0      # 앞에서 몇 번 페이지 읽기를 막을지
    caption_fail = 99  # 자막을 몇 번 막을지
    caption_ok_client = None  # 이 접속 방식이면 자막이 받아짐

    def __init__(self, opts=None):
        self.opts = opts or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False, **kw):
        FakeYDL.calls.append(self.opts.get("extractor_args", {}).get("youtube", {}).get("player_client"))
        if FakeYDL.page_fail > 0:
            FakeYDL.page_fail -= 1
            raise RuntimeError("ERROR: [youtube] abc: Sign in to confirm you're not a bot")
        return dict(INFO)

    def urlopen(self, url):
        pc = self.opts.get("extractor_args", {}).get("youtube", {}).get("player_client")
        if FakeYDL.caption_ok_client and pc == FakeYDL.caption_ok_client:
            import io
            return io.BytesIO(b'{"events":[{"tStartMs":2000,"segs":[{"utf8":"tv"}]}]}')
        if FakeYDL.caption_fail > 0:
            FakeYDL.caption_fail -= 1
            raise _e429()
        import io
        return io.BytesIO(b'{"events":[{"tStartMs":1000,"segs":[{"utf8":"hello"}]}]}')


def _setup(monkeypatch, page_fail, caption_fail, ok_client=None):
    FakeYDL.calls, FakeYDL.page_fail, FakeYDL.caption_fail, FakeYDL.caption_ok_client = [], page_fail, caption_fail, ok_client
    monkeypatch.setattr(collect, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(collect.time, "sleep", lambda s: None)
    monkeypatch.setattr(collect, "_fetch", lambda url: (_ for _ in ()).throw(_e429()))


def test_caption_429_keeps_description_and_comments(monkeypatch):
    _setup(monkeypatch, 0, 99)
    d = collect.video_detail("https://youtu.be/abc", 5)
    assert d["description"] == "설명란" and len(d["comments"]) == 1
    assert d["transcript"] == [] and "429" in d["transcript_error"]


def test_caption_429_then_ok(monkeypatch):
    _setup(monkeypatch, 0, 1)
    d = collect.video_detail("https://youtu.be/abc", 5)
    assert d["transcript"] == [{"start": 1.0, "text": "hello"}] and not d["transcript_error"]


def test_page_blocked_retries_other_client(monkeypatch):
    _setup(monkeypatch, 1, 0)
    d = collect.video_detail("https://youtu.be/abc", 5)
    assert d["title"] == "t" and len(FakeYDL.calls) == 2 and FakeYDL.calls[1] == ["tv", "web_safari"]


def test_other_errors_not_retried(monkeypatch):
    _setup(monkeypatch, 0, 0)

    def boom(self, url, download=False, **kw):
        raise RuntimeError("Video unavailable")
    monkeypatch.setattr(FakeYDL, "extract_info", boom)
    try:
        collect.video_detail("https://youtu.be/abc", 5)
        assert False
    except RuntimeError as e:
        assert "unavailable" in str(e)


def test_caption_429_other_client(monkeypatch):
    _setup(monkeypatch, 0, 99, ok_client=["android_vr"])
    d = collect.video_detail("https://youtu.be/abc", 5)
    assert d["transcript"] == [{"start": 2.0, "text": "tv"}] and not d["transcript_error"]
    assert d["description"] == "설명란" and len(d["comments"]) == 1


def test_caption_429_transcript_panel(monkeypatch):
    """자막 파일이 계속 막히면 '스크립트 보기' 창의 길(get_transcript)로 받는다."""
    import io
    import json as _j
    _setup(monkeypatch, 0, 99)
    page = '<script>{"INNERTUBE_API_KEY":"KEY1","INNERTUBE_CONTEXT_CLIENT_VERSION":"2.2026","VISITOR_DATA":"VIS\\u003d","getTranscriptEndpoint":{"params":"PARAMS1\\u003d"}}</script>'
    panel = {"actions": [{"updateEngagementPanelAction": {"content": {"transcriptRenderer": {"body": {"initialSegments": [
        {"transcriptSegmentRenderer": {"startMs": "62000", "snippet": {"runs": [{"text": "두 번째 줄"}]}}},
        {"transcriptSegmentRenderer": {"startMs": "1000", "snippet": {"runs": [{"text": "첫 줄"}]}}}]}}}}}]}
    sent = {}

    def urlopen(self, req):
        url = getattr(req, "url", req)
        if "get_transcript" in str(url):
            sent["body"] = _j.loads(req.data.decode())
            return io.BytesIO(_j.dumps(panel).encode())
        if "watch?v=" in str(url):
            return io.BytesIO(page.encode())
        raise _e429()
    monkeypatch.setattr(FakeYDL, "urlopen", urlopen)
    d = collect.video_detail("https://youtu.be/abcdefghijk", 5)
    assert d["transcript"] == [{"start": 1.0, "text": "첫 줄"}, {"start": 62.0, "text": "두 번째 줄"}]
    assert not d["transcript_error"] and sent["body"]["params"] == "PARAMS1=" and sent["body"]["context"]["client"]["visitorData"] == "VIS="
