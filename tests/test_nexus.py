import httpx
import pytest

from careerbridge.nexus import Nexus, NexusError, ORIGIN


def test_only_verified_relative_nexus_routes():
    env = {"NEXUS_API_KEY": "synthetic-key", "NEXUS_VISION_MODEL": "synthetic",
           "NEXUS_VISION_PATH": "/account-provided-route"}
    def handler(request):
        assert str(request.url) == ORIGIN + env["NEXUS_VISION_PATH"]
        assert request.headers["authorization"] == "Bearer synthetic-key"
        assert b"data:image/png;base64" in request.content
        return httpx.Response(200, json={"choices": [{"message": {"content": "Built a SQL report"}}]})
    nexus = Nexus(env, httpx.MockTransport(handler))
    with pytest.raises(NexusError):
        nexus.vision(b"example")
    assert nexus.vision(b"example", probe=True) == "Built a SQL report"
    env["NEXUS_VISION_VERIFIED"] = "1"
    assert nexus.vision(b"example") == "Built a SQL report"
    for path in ("https://example.com", "//example.com", "/../escape", "/%2fredirect", "/x?next=y"):
        env["NEXUS_VISION_PATH"] = path
        assert not nexus.available("VISION")
        with pytest.raises(NexusError):
            nexus.vision(b"example")


def test_transcription_speech_and_redirects():
    visited = []
    def handler(request):
        visited.append(request.url.path)
        if request.url.path == "/transcription":
            assert b"recording.mp3" in request.read()
            return httpx.Response(200, json={"text": "A synthetic answer."})
        if request.url.path == "/speech":
            assert b"approved text" in request.content
            return httpx.Response(200, content=b"RIFFxxxxWAVEsynthetic")
        return httpx.Response(307, headers={"Location": "https://elsewhere.invalid/collect"})
    env = {"NEXUS_API_KEY": "synthetic", "NEXUS_SPEECH_VOICE": "example"}
    for op in ("TRANSCRIPTION", "SPEECH"):
        env.update({f"NEXUS_{op}_MODEL": "fixture", f"NEXUS_{op}_PATH": "/" + op.lower(),
                    f"NEXUS_{op}_VERIFIED": "1"})
    nexus = Nexus(env, httpx.MockTransport(handler))
    assert nexus.transcribe(b"example", "audio/mpeg", "mp3") == "A synthetic answer."
    assert nexus.speech("approved text")[0] == "audio/wav"
    env["NEXUS_SPEECH_PATH"] = "/redirect"
    with pytest.raises(NexusError, match="307"):
        nexus.speech("approved text")
    assert visited == ["/transcription", "/speech", "/redirect"]
