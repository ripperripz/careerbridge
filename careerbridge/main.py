from contextlib import asynccontextmanager
import hmac
import os
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import quote, urlencode

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware

from .analysis import SKILLS, analyze, redact
from .demo import DEFAULT_TITLE, FIXTURES, PROMPT, offline_speech, sample, spoken_text
from .intake import (AUDIO_BYTES, IMAGE_BYTES, MAX_BODY, RESUME_BYTES, IntakeError, bounded_text,
                     inspect_audio, read_upload, resume_text, screenshot)
from .models import Attempt, Coaching, Source
from .nexus import Nexus, NexusError
from .storage import Conflict, Media, Store, persistent_secret

BASE = Path(__file__).parent
STATUS = {"draft": "Draft", "in_review": "In review", "approved": "Approved"}
SECURITY_HEADERS = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "permissions-policy": "microphone=(self), camera=(), geolocation=()",
    "content-security-policy": (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
        "form-action 'self'; img-src 'self' blob:; media-src 'self' blob:"
    ),
}


class RequestLimits:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def secure_send(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                headers.extend((key.encode(), value.encode()) for key, value in SECURITY_HEADERS.items())
                if not scope["path"].startswith("/static/"):
                    headers.append((b"cache-control", b"no-store"))
            await send(message)

        if scope["method"] == "POST":
            received = 0
            content_length = dict(scope["headers"]).get(b"content-length", b"0")
            if not content_length.isdigit() or len(content_length) > 9 or int(content_length) > MAX_BODY:
                await PlainTextResponse("Request exceeds the upload limit.", status_code=413)(scope, receive, secure_send)
                return

            async def capped_receive():
                nonlocal received
                event = await receive()
                received += len(event.get("body", b""))
                if received > MAX_BODY:
                    raise HTTPException(413, "Request exceeds the upload limit.")
                return event

            await self.app(scope, capped_receive, secure_send)
        else:
            await self.app(scope, receive, secure_send)


def create_app(db_path: Path | None = None, nexus: Nexus | None = None) -> FastAPI:
    load_dotenv()
    db_path = db_path or Path(os.getenv("CAREERBRIDGE_DB", "data/careerbridge.sqlite3"))
    db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    store = Store(db_path)
    nexus = nexus or Nexus()
    passcode = os.getenv("CAREERBRIDGE_MENTOR_CODE", "").strip()
    secure_cookie = os.getenv("CAREERBRIDGE_HTTPS", "0") == "1"
    templates = Jinja2Templates(directory=BASE / "templates")

    @asynccontextmanager
    async def lifespan(_app):
        store.setup()
        yield

    app = FastAPI(title="CareerBridge", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(SessionMiddleware, secret_key=persistent_secret(db_path.parent / ".session-secret"),
                       session_cookie="careerbridge", same_site="strict", https_only=secure_cookie)
    app.add_middleware(RequestLimits)
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

    def owner(request: Request) -> str:
        if "owner" not in request.session:
            request.session["owner"] = token_urlsafe(24)
        return request.session["owner"]

    def is_mentor(request: Request) -> bool:
        return request.session.get("mentor") is True

    def can_review(request: Request, attempt: Attempt) -> bool:
        return attempt.state != "draft" and (is_mentor(request) or attempt.sample)

    def csrf(request: Request, data):
        token = request.session.get("csrf")
        if not token or not hmac.compare_digest(token.encode(), str(data.get("csrf", "")).encode()):
            raise HTTPException(403, "This form expired. Reload the page and try again.")

    def render(request: Request, name: str, active: str, *, status_code: int = 200, **data):
        owner(request)
        if "csrf" not in request.session:
            request.session["csrf"] = token_urlsafe(32)
        return templates.TemplateResponse(request=request, name=name, status_code=status_code, context={
            "active": active, "csrf": request.session["csrf"], "statuses": STATUS,
            "vision": nexus.available("VISION"), "transcription": nexus.available("TRANSCRIPTION"),
            "speech": nexus.available("SPEECH"), "mentor": is_mentor(request),
            "message": request.query_params.get("message", "")[:300], **data,
        })

    def redirect(path: str, message: str = ""):
        return RedirectResponse(path + ("?" + urlencode({"message": message}) if message else ""), 303)

    def load(request: Request, identifier: str) -> Attempt:
        attempt = store.get(identifier, owner(request), is_mentor(request))
        if not attempt:
            raise HTTPException(404, "This attempt is unavailable in your workspace.")
        return attempt

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return render(request, "error.html", "", status_code=exc.status_code, error=exc.detail)

    @app.get("/healthz")
    def health():
        with store.connection() as db:
            db.execute("SELECT 1 FROM attempts LIMIT 1")
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request):
        return render(request, "dashboard.html", "home", attempts=store.list(owner(request)))

    @app.get("/practice", response_class=HTMLResponse)
    def practice(request: Request):
        return render(request, "intake.html", "practice", prompt=PROMPT, errors=[], form={})

    @app.get("/sample-preview")
    def sample_preview():
        return Response((FIXTURES / "dashboard.png").read_bytes(), media_type="image/png")

    @app.post("/sample")
    async def create_sample(request: Request):
        async with request.form(max_fields=2, max_files=0) as data:
            csrf(request, data)
        report, media = await run_in_threadpool(sample)
        identifier = await run_in_threadpool(store.create, owner(request), DEFAULT_TITLE, PROMPT,
                                             "Synthetic demo · deterministic", True, report, media)
        return redirect(f"/attempts/{identifier}")

    @app.post("/attempts")
    async def create_attempt(request: Request):
        form = {}
        try:
            async with request.form(max_fields=17, max_files=4, max_part_size=100_000) as data:
                csrf(request, data)
                for name in ("title", "question", "resume_text", "job", "transcript", "caption_1", "caption_2"):
                    form[name] = str(data.get(name, "") or "")
                title = bounded_text(form["title"], "a practice title", limit=90)
                question = bounded_text(form["question"], "an interview question", limit=300)
                job = redact(bounded_text(form["job"], "a job description"))
                resume_file = data.get("resume_file")
                resume_data = await read_upload(resume_file if isinstance(resume_file, UploadFile) else None, RESUME_BYTES)
                if bool(resume_data) == bool(form["resume_text"].strip()):
                    raise IntakeError("Provide the resume as a file or pasted text.")
                resume = (await run_in_threadpool(resume_text, resume_file.filename, resume_data)
                          if resume_data else bounded_text(form["resume_text"], "resume text"))
                resume = bounded_text(redact(resume), "project and skill details on the resume")
                job = bounded_text(job, "job requirements")
                transcript = bounded_text(form["transcript"], "the transcript", required=False)
                recording = data.get("audio")
                recording = recording if isinstance(recording, UploadFile) else None
                audio = await read_upload(recording, AUDIO_BYTES)
                media = []
                used_nexus = False
                transcript_origin = "Student-provided transcript"
                consent = data.get("nexus_consent") == "yes"
                if audio:
                    mime, ext = await run_in_threadpool(inspect_audio, audio)
                    media.append(Media("answer", mime, audio))
                    if not transcript:
                        if not nexus.available("TRANSCRIPTION") or not consent:
                            raise IntakeError("Paste a transcript, or enable and authorize verified Nexus transcription.")
                        transcript = await run_in_threadpool(nexus.transcribe, audio, mime, ext)
                        transcript_origin = "Nexus transcription · compare with the recording"
                        used_nexus = True
                transcript = bounded_text(redact(transcript), "a usable interview transcript")
                sources = [
                    Source(id="resume", kind="resume", label="Resume text", text=resume),
                    Source(id="job", kind="job", label="Job description", text=job),
                    Source(id="transcript", kind="transcript", label="Interview transcript", text=transcript,
                           media="answer" if audio else None, origin=transcript_origin),
                ]
                for index in (1, 2):
                    file = data.get(f"screenshot_{index}")
                    raw = await read_upload(file if isinstance(file, UploadFile) else None, IMAGE_BYTES)
                    caption = bounded_text(form[f"caption_{index}"], "screenshot text", required=False)
                    if not raw:
                        if caption:
                            raise IntakeError(f"Attach screenshot {index} for its excerpt.")
                        continue
                    image = await run_in_threadpool(screenshot, raw)
                    origin = "Student-provided screenshot excerpt · compare with the attachment"
                    if not caption and consent and nexus.available("VISION"):
                        caption = await run_in_threadpool(nexus.vision, image)
                        origin = "Nexus image extraction · compare with the attachment"
                        used_nexus = True
                    elif not caption:
                        origin = "Attachment only · add an excerpt to use it as evidence"
                    identifier = f"project-{index}"
                    sources.append(Source(id=identifier, kind="project", label=f"Project screenshot {index}",
                                          text=redact(caption), media=identifier, origin=origin))
                    media.append(Media(identifier, "image/png", image))
            report = await run_in_threadpool(analyze, sources, question)
            method = "Nexus extraction · deterministic rubric" if used_nexus else "Offline · deterministic"
            identifier = await run_in_threadpool(store.create, owner(request), title, question, method, False, report, media)
            return redirect(f"/attempts/{identifier}")
        except (IntakeError, NexusError) as exc:
            return render(request, "intake.html", "practice", status_code=422, prompt=PROMPT,
                          errors=[str(exc)], form=form)

    @app.get("/history")
    def history(request: Request):
        return render(request, "history.html", "history", attempts=store.list(owner(request)), queue=False)

    @app.get("/mentor")
    def mentor_queue(request: Request):
        return render(request, "history.html", "mentor",
                      attempts=store.list(owner(request), queue=True, mentor=is_mentor(request)),
                      queue=True, configured=bool(passcode))

    @app.post("/mentor/access")
    async def mentor_access(request: Request):
        async with request.form(max_fields=3, max_files=0) as data:
            csrf(request, data)
            if data.get("action") == "exit":
                request.session.pop("mentor", None)
                return redirect("/mentor", "Mentor access ended.")
            key = str(data.get("code", ""))
            if not passcode or not hmac.compare_digest(key.encode(), passcode.encode()):
                raise HTTPException(403, "The mentor access code was not accepted.")
            request.session["mentor"] = True
        return redirect("/mentor")

    @app.get("/attempts/{identifier}")
    def report_page(request: Request, identifier: str):
        attempt = load(request, identifier)
        return render(request, "report.html", "history", attempt=attempt, source_index={
            source.id: source for source in attempt.report.sources
        }, can_review=can_review(request, attempt), skills=", ".join(SKILLS))

    @app.post("/attempts/{identifier}/submit")
    async def submit(request: Request, identifier: str):
        attempt = store.get(identifier, owner(request))
        if not attempt:
            raise HTTPException(404, "Attempt unavailable.")
        async with request.form(max_fields=2, max_files=0) as data:
            csrf(request, data)
        try:
            store.submit(attempt.id, owner(request))
        except Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        return redirect(f"/attempts/{identifier}", "Submitted to the mentor queue.")

    @app.post("/attempts/{identifier}/review")
    async def review(request: Request, identifier: str):
        attempt = load(request, identifier)
        if not can_review(request, attempt):
            raise HTTPException(403, "Mentor access is required to edit this review.")
        async with request.form(max_fields=13, max_files=0) as data:
            csrf(request, data)
            try:
                revision = int(str(data.get("revision", "")))
                action = data.get("action")
                if action not in ("approve", "save"):
                    raise ValueError
                coaching = Coaching(
                    plan=[line.strip() for line in str(data.get("plan", "")).splitlines() if line.strip()],
                    questions=[str(data.get(f"question_{index}", "")) for index in range(1, 6)],
                    note=str(data.get("note", "")).strip(),
                )
                confirmed = {str(value) for value in data.getlist("confirmed")}
                store.review(attempt, revision, coaching, action == "approve", confirmed)
            except (ValidationError, ValueError) as exc:
                if isinstance(exc, Conflict):
                    raise HTTPException(409, str(exc)) from exc
                raise HTTPException(422, "Provide 1–5 short plan lines and all five practice questions.") from exc
        return redirect(f"/attempts/{identifier}", "Feedback approved." if action == "approve" else "Review draft saved.")

    @app.get("/attempts/{identifier}/media/{media_id}")
    def media_file(request: Request, identifier: str, media_id: str):
        attempt = load(request, identifier)
        stream = store.media(attempt, media_id)
        if not stream:
            raise HTTPException(404, "Attachment unavailable.")
        return Response(stream.data, media_type=stream.mime)

    @app.post("/attempts/{identifier}/speech")
    async def speak(request: Request, identifier: str):
        attempt = load(request, identifier)
        async with request.form(max_fields=2, max_files=0) as data:
            csrf(request, data)
            consent = data.get("nexus_consent") == "yes"
        if attempt.state != "approved":
            raise HTTPException(403, "Spoken feedback unlocks after mentor approval.")
        try:
            text = spoken_text(attempt.report.coaching)
            if nexus.available("SPEECH") and consent:
                result = await run_in_threadpool(nexus.speech, text)
            else:
                result = await run_in_threadpool(offline_speech, text)
        except NexusError as exc:
            raise HTTPException(502, str(exc)) from exc
        if not result:
            raise HTTPException(503, "Install eSpeak NG for offline speech, or configure verified Nexus speech.")
        latest = load(request, identifier)
        if latest.state != "approved" or latest.revision != attempt.revision:
            raise HTTPException(409, "The review changed. Reload to access the approved feedback.")
        mime, audio = result
        ext = "wav" if mime == "audio/wav" else "mp3"
        return Response(audio, media_type=mime,
                        headers={"Content-Disposition": f"inline; filename={quote('careerbridge-feedback.' + ext)}"})

    return app


def application():
    return create_app()
