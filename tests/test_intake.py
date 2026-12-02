from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pytest

from careerbridge.demo import FIXTURES
from careerbridge.intake import IntakeError, inspect_audio, resume_text, screenshot


def test_utf8_docx_pdf():
    assert resume_text("resume.txt", b"\xef\xbb\xbfI use SQL.") == "I use SQL."
    docx = BytesIO()
    with ZipFile(docx, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Python project</w:t></w:r></w:p></w:body></w:document>')
    assert resume_text("resume.docx", docx.getvalue()) == "Python project"
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 16 Tf 30 700 Td (Built a SQL report) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    pdf = BytesIO()
    writer.write(pdf)
    assert resume_text("resume.pdf", pdf.getvalue()) == "[Page 1]\nBuilt a SQL report"


def test_invalid_and_hostile_formats():
    with pytest.raises(IntakeError):
        resume_text("bad.pdf", b"<script>not a PDF</script>")
    with pytest.raises(IntakeError):
        screenshot(b"<svg onload='alert()'/>")
    with pytest.raises(IntakeError):
        inspect_audio(b"<script>not audio</script>")
    unsafe = BytesIO()
    with ZipFile(unsafe, "w") as archive:
        archive.writestr("word/document.xml", '<!DOCTYPE doc [<!ENTITY a SYSTEM "file:///etc/passwd">]><doc>&a;</doc>')
    with pytest.raises(IntakeError):
        resume_text("unsafe.docx", unsafe.getvalue())


def test_image_metadata_removed():
    output = BytesIO()
    Image.new("RGB", (40, 30)).save(output, "JPEG", comment=b"secret")
    image_data = screenshot(output.getvalue())
    with Image.open(BytesIO(image_data)) as image:
        assert image.format == "PNG"
        assert image.info == {}


def test_audio_fixture_has_about_two_minutes():
    from shutil import which
    if not which("ffprobe"):
        pytest.skip("FFmpeg is optional for the bundled demo")
    assert inspect_audio((FIXTURES / "answer.mp3").read_bytes()) == ("audio/mpeg", "mp3")


def test_audio_duration_na_is_rejected():
    with patch("careerbridge.intake.subprocess.run") as run:
        run.return_value.stdout = b'{"format":{"duration":"N/A"},"streams":[{"codec_type":"audio"}]}'
        with pytest.raises(IntakeError):
            inspect_audio(b"ID3synthetic-header")
