from pathlib import Path
from shutil import which
import subprocess
import tempfile

from .analysis import analyze, redact
from .models import Coaching, Source
from .storage import Media

FIXTURES = Path(__file__).with_name("fixtures")
PROMPT = "Tell me about a project you're proud of."
DEFAULT_TITLE = "Junior Data Analyst"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8").strip()


def sample():
    sources = [
        Source(id="resume", kind="resume", label="Synthetic resume", text=redact(fixture("resume-a.txt"))),
        Source(id="job", kind="job", label="Junior Data Analyst posting", text=fixture("job.txt")),
        Source(id="transcript", kind="transcript", label="Interview transcript",
               text=fixture("transcript.txt"), media="answer", origin="Prepared demo transcript"),
    ]
    media = [Media("answer", "audio/mpeg", (FIXTURES / "answer.mp3").read_bytes())]
    for i, (stem, label) in enumerate([("query", "Reporting pipeline"), ("dashboard", "Weekly sales dashboard")], 1):
        identifier = f"project-{i}"
        sources.append(Source(id=identifier, kind="project", label=label, text=fixture(stem + ".txt"),
                              media=identifier, origin="Prepared excerpt from synthetic screenshot", confirmed=True))
        media.append(Media(identifier, "image/png", (FIXTURES / f"{stem}.png").read_bytes()))
    return analyze(sources, PROMPT), media


def spoken_text(coaching: Coaching) -> str:
    return " ".join([coaching.note, "Here is your practice plan.", *coaching.plan]).strip()


def offline_speech(text: str) -> tuple[str, bytes] | None:
    """Classic text-to-phoneme/formant voices, without network or model inference."""
    if text == fixture("feedback.txt") and (FIXTURES / "feedback.mp3").is_file():
        return "audio/mpeg", (FIXTURES / "feedback.mp3").read_bytes()
    espeak = which("espeak-ng") or which("espeak")
    try:
        if espeak:
            output = subprocess.run([espeak, "--stdout", "--stdin", "-s", "145"], input=text.encode(),
                                    capture_output=True, check=True, timeout=12).stdout
            if output.startswith(b"RIFF"):
                return "audio/wav", output
        if which("say") and which("ffmpeg"):
            with tempfile.TemporaryDirectory() as tmp:
                aiff = str(Path(tmp) / "feedback.aiff")
                wav = str(Path(tmp) / "feedback.wav")
                subprocess.run(["say", "-v", "Fred", "-r", "145", "-o", aiff, "-f", "-"],
                               input=text.encode(), capture_output=True, check=True, timeout=20)
                subprocess.run(["ffmpeg", "-v", "error", "-i", aiff, "-ar", "22050", wav],
                               capture_output=True, check=True, timeout=12)
                data = Path(wav).read_bytes()
                return ("audio/wav", data) if len(data) > 4096 else None
    except (OSError, subprocess.SubprocessError):
        return None
    return None
