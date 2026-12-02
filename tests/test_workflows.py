import re
from shutil import which

from fastapi.testclient import TestClient
import pytest

from careerbridge.demo import FIXTURES, fixture, sample
from careerbridge.intake import MAX_BODY
from careerbridge.main import create_app
from careerbridge.nexus import Nexus


def token(response, name="csrf"):
    match = re.search(fr'name="{name}" value="([^"]+)"', response.text)
    assert match, response.text[:3000]
    return match[1]


def review_form(page):
    coaching = sample()[0].coaching
    return {"csrf": token(page), "revision": token(page, "revision"), "note": "",
            "action": "approve", "plan": "\n".join(coaching.plan),
            **{f"question_{i}": item for i, item in enumerate(coaching.questions, 1)}}


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("CAREERBRIDGE_MENTOR_CODE", "sample-workspace-mentor-access")
    return create_app(tmp_path / "test.sqlite3", Nexus({}))


def test_sample_flow_approval_gate_playback_and_history(app):
    with TestClient(app) as student, TestClient(app) as outsider:
        home = student.get("/")
        assert home.status_code == 200
        assert "Open sample attempt" in home.text
        assert "frame-ancestors" in home.headers["content-security-policy"]
        assert student.post("/sample", data={"csrf": "wrong"}).status_code == 403
        created = student.post("/sample", data={"csrf": token(home)}, follow_redirects=False)
        assert created.status_code == 303
        route = created.headers["location"]
        report = student.get(route)
        assert "Machine learning" in report.text and "Unsupported" in report.text
        assert "Weakly Supported" in report.text and "Five practice questions" in report.text
        assert outsider.get(route).status_code == 404
        assert outsider.get(route + "/media/answer").status_code == 404
        assert student.get(route + "/media/project-1").headers["content-type"] == "image/png"
        assert student.post(route + "/speech", data={"csrf": token(report)}).status_code == 403
        assert "Play approved feedback" not in report.text
        submitted = student.post(route + "/submit", data={"csrf": token(report)})
        assert submitted.status_code == 200
        assert route in student.get("/mentor").text
        details = review_form(submitted)
        invalid = {**details, "question_5": ""}
        assert student.post(route + "/review", data=invalid).status_code == 422
        approved = student.post(route + "/review", data=details)
        assert approved.status_code == 200 and "Play approved feedback" in approved.text
        audio = student.post(route + "/speech", data={"csrf": token(approved)})
        assert audio.status_code == 200 and audio.headers["content-type"] == "audio/mpeg"
        assert len(audio.content) > 10_000
        assert student.post(route + "/review", data=details).status_code == 409
        updated = {**review_form(approved), "note": "Keep the source excerpt short.", "action": "save"}
        reopened = student.post(route + "/review", data=updated)
        assert "Keep the source excerpt short." in reopened.text
        assert student.post(route + "/speech", data={"csrf": token(reopened)}).status_code == 403
        assert "Contribution <b>2/4" in student.get("/history").text


def test_real_mentor_confirms_attachment_and_students_cannot_self_approve(app):
    with TestClient(app) as student, TestClient(app) as mentor:
        csrf = token(student.get("/practice"))
        data = {"csrf": csrf, "title": "My data practice", "question": "Tell me about a project.",
                "job": fixture("job.txt"), "caption_1": fixture("query.txt"), "transcript": fixture("transcript.txt")}
        files = {"resume_file": ("resume.txt", fixture("resume-a.txt")), "screenshot_1": (
            "../../query.png", (FIXTURES / "query.png").read_bytes(), "text/html"
        )}
        if which("ffprobe"):
            files["audio"] = ("answer.mp3", (FIXTURES / "answer.mp3").read_bytes(), "audio/mpeg")
        created = student.post("/attempts", data=data, files=files, follow_redirects=False)
        assert created.status_code == 303, created.text
        route = created.headers["location"]
        initial = student.get(route)
        assert "Weakly Supported" in initial.text and "Unsupported" in initial.text
        assert mentor.get(route).status_code == 404
        assert student.post(route + "/submit", data={"csrf": csrf}).status_code == 200
        assert student.post(route + "/review", data={"csrf": csrf}).status_code == 403
        assert mentor.get(route).status_code == 404
        key = token(mentor.get("/mentor"))
        assert mentor.post("/mentor/access", data={"csrf": key, "code": "wrong"}).status_code == 403
        assert mentor.post("/mentor/access", data={"csrf": key, "code": "sample-workspace-mentor-access"}).status_code == 200
        page = mentor.get(route)
        assert page.status_code == 200 and "Mentor editor" in page.text
        approved = mentor.post(route + "/review", data={**review_form(page), "confirmed": "project-1"})
        assert approved.status_code == 200
        assert "Checked by mentor" in approved.text
        assert re.search(r'<span class="rating supported">Supported', student.get(route).text)


def test_upload_cap_and_offline_transcript_error(app):
    with TestClient(app) as client:
        assert client.post("/attempts", headers={"Content-Length": str(MAX_BODY + 1)}).status_code == 413
        csrf = token(client.get("/practice"))
        response = client.post("/attempts", data={"csrf": csrf, "title": "Example", "question": "A project?",
                               "job": "SQL", "resume_text": "Python", "transcript": ""})
        assert response.status_code == 422
        assert "usable interview transcript" in response.text
