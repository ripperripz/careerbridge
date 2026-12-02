import io
import json
from pathlib import Path
import subprocess
import tempfile
import warnings
from zipfile import BadZipFile, ZipFile

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from starlette.datastructures import UploadFile

MAX_TEXT = 24_000
RESUME_BYTES = 4 * 1024**2
IMAGE_BYTES = 4 * 1024**2
AUDIO_BYTES = 12 * 1024**2
MAX_BODY = 30 * 1024**2


class IntakeError(ValueError):
    pass


async def read_upload(file: UploadFile | None, limit: int) -> bytes:
    if not file or not file.filename:
        return b""
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise IntakeError(f"An upload exceeds the {limit // 1024**2} MiB limit.")
    if not data:
        raise IntakeError("An uploaded file is empty.")
    return data


def bounded_text(value: str, label: str, *, required: bool = True, limit: int = MAX_TEXT) -> str:
    text = value.strip()
    if required and not text:
        raise IntakeError(f"Provide {label}.")
    if len(text) > limit or "\0" in text:
        raise IntakeError(f"{label.capitalize()} contains invalid text or exceeds {limit:,} characters.")
    return text


def resume_text(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    try:
        if suffix == ".pdf" and data.startswith(b"%PDF-"):
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted or len(reader.pages) > 12:
                raise IntakeError("Use an unlocked PDF with up to 12 pages.")
            pages = []
            for index, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append(f"[Page {index}]\n{text}")
            result = "\n\n".join(pages)
            if not result:
                raise IntakeError("This PDF has no selectable text. Paste its content or upload a DOCX or TXT.")
        elif suffix == ".docx" and data.startswith(b"PK\x03\x04"):
            with ZipFile(io.BytesIO(data)) as archive:
                members = archive.infolist()
                if (len(members) > 500 or sum(item.file_size for item in members) > 16 * 1024**2
                        or len({item.filename for item in members}) != len(members)
                        or any(item.flag_bits & 1 for item in members)):
                    raise IntakeError("This DOCX archive exceeds the processing limits.")
                xml_info = archive.getinfo("word/document.xml")
                if xml_info.file_size > 2 * 1024**2:
                    raise IntakeError("This DOCX document is too large.")
                root = ElementTree.fromstring(archive.read(xml_info))
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                result = "\n".join("".join(node.text or "" for node in p.iter(ns + "t")) for p in root.iter(ns + "p"))
        elif suffix == ".txt":
            result = data.decode("utf-8-sig")
        else:
            raise IntakeError("Upload a PDF, DOCX, or UTF-8 TXT resume.")
    except IntakeError:
        raise
    except (BadZipFile, PyPdfError, ValueError, KeyError, OSError, SyntaxError, RuntimeError,
            ElementTree.ParseError, DefusedXmlException, RecursionError) as exc:
        raise IntakeError("The resume could not be read. Export it again or paste its text.") from exc
    return bounded_text(result, "resume text")


def screenshot(data: bytes) -> bytes:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as image:
                if getattr(image, "n_frames", 1) != 1 or image.width * image.height > 12_000_000:
                    raise IntakeError("Use a still screenshot under 12 megapixels.")
                clean = ImageOps.exif_transpose(image).convert("RGB")
                clean.thumbnail((1920, 1920))
                output = io.BytesIO()
                clean.save(output, "PNG")
                return output.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning, OSError) as exc:
        raise IntakeError("Upload a readable PNG, JPG, or WebP screenshot.") from exc


def inspect_audio(data: bytes) -> tuple[str, str]:
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        formats, mime, ext = "wav", "audio/wav", "wav"
    elif data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 255 and data[1] & 224 == 224):
        formats, mime, ext = "mp3", "audio/mpeg", "mp3"
    elif data.startswith(b"OggS"):
        formats, mime, ext = "ogg", "audio/ogg", "ogg"
    elif data.startswith(b"\x1aE\xdf\xa3"):
        formats, mime, ext = "matroska,webm", "audio/webm", "webm"
    elif data[4:8] == b"ftyp":
        formats, mime, ext = "mov", "audio/mp4", "m4a"
    else:
        raise IntakeError("Use a WAV, MP3, M4A, Ogg, or WebM audio recording.")
    # Some MediaRecorder WebM files have no duration header. Remuxing yields a measured container duration.
    try:
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / f"input.{ext}"
            source.write_bytes(data)
            result = subprocess.run(
                ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-f", formats, "-show_entries",
                 "format=duration:stream=codec_type", "-of", "json", str(source)],
                capture_output=True, timeout=5, check=True,
            )
            metadata = json.loads(result.stdout)
            streams = metadata.get("streams", [])
            if len(streams) != 1 or streams[0].get("codec_type") != "audio":
                raise IntakeError("The file must contain exactly one audio track.")
            measured = metadata.get("format", {}).get("duration")
            if measured in (None, "N/A") and ext == "webm":
                remuxed = Path(folder) / "measured.webm"
                subprocess.run(["ffmpeg", "-v", "error", "-protocol_whitelist", "file", "-f", formats,
                                "-i", str(source), "-map", "0:a:0", "-c", "copy", str(remuxed)],
                               capture_output=True, timeout=8, check=True)
                result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                         "json", str(remuxed)], capture_output=True, timeout=5, check=True)
                measured = json.loads(result.stdout).get("format", {}).get("duration")
            if not 0 < float(measured or 0) <= 180:
                raise IntakeError("Use an audio recording between 0 and 180 seconds.")
    except FileNotFoundError as exc:
        raise IntakeError("Install FFmpeg to validate audio, or submit a transcript.") from exc
    except IntakeError:
        raise
    except (subprocess.SubprocessError, ValueError) as exc:
        raise IntakeError("The audio could not be validated. Try a new recording or paste a transcript.") from exc
    return mime, ext
