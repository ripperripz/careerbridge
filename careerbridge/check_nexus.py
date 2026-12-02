"""Run explicit account capability probes using only bundled synthetic data."""
import argparse

from dotenv import load_dotenv

from .demo import FIXTURES
from .intake import IntakeError, inspect_audio
from .nexus import Nexus, NexusError, OPERATIONS


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", nargs="?", choices=[item.lower() for item in OPERATIONS])
    args = parser.parse_args()
    load_dotenv()
    nexus = Nexus()
    failed = False
    for operation in ([args.operation.upper()] if args.operation else OPERATIONS):
        if not nexus.configured(operation):
            print(f"{operation}: unverified · required Nexus account settings are missing or invalid.")
            failed = True
            continue
        try:
            if operation == "VISION":
                extracted = nexus.vision((FIXTURES / "query.png").read_bytes(), probe=True)
                if not all(term in extracted.casefold() for term in ("sql", "group by")):
                    raise NexusError("The response did not identify the expected screenshot text.")
            elif operation == "TRANSCRIPTION":
                extracted = nexus.transcribe((FIXTURES / "answer.mp3").read_bytes(), "audio/mpeg", "mp3", probe=True)
                if not all(term in extracted.casefold() for term in ("retail", "sales")):
                    raise NexusError("The response did not include the expected recording text.")
            else:
                _, audio = nexus.speech("CareerBridge sample practice feedback.", probe=True)
                inspect_audio(audio)
        except (IntakeError, NexusError) as exc:
            print(f"{operation}: unverified · {exc}")
            failed = True
        else:
            print(f"{operation}: synthetic probe passed · set NEXUS_{operation}_VERIFIED=1 to enable.")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
