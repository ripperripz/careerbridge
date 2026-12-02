# CareerBridge

CareerBridge is a FastAPI and SQLite interview practice workspace for final-year students and placement mentors. A student can submit a resume, job description, two screenshots and an interview answer. Reports show claim verification, job gaps, transcript rubric checks, a practice plan and exactly five questions. A mentor can check image evidence against the screenshot, edit the coaching, and approve spoken feedback. Practice history displays each attempt’s four rubric dimensions.

## Run locally

Use Python 3.11 or newer. FFmpeg is required for uploaded or recorded audio validation. Install eSpeak NG to generate edited feedback offline on Linux or Windows. On macOS the app can use the built-in Fred voice and FFmpeg. The bundled sample runs without either tool when played as supplied.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m uvicorn careerbridge.main:application --factory --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Browser microphone recording requires localhost or HTTPS. Use a current Chromium, Firefox or Safari release. The server accepts interview audio up to 3 minutes and the recorder stops at 2 minutes.

```sh
python -m pytest -q
```

## Run in Google Colab

Download [CareerBridge-Colab.ipynb](CareerBridge-Colab.ipynb), open it in [Google Colab](https://colab.research.google.com/), and select **Runtime → Run all**. The notebook embeds the project and synthetic materials. It includes an inline report, a mentor approval walkthrough, and an optional browser preview.

## Walk through the sample

1. Select **Open sample attempt** from the overview. The synthetic Junior Data Analyst packet includes a resume, two screenshots, an approximately two-minute recording and a prepared transcript. SQL and Python have supporting evidence, Tableau is weakly supported, and machine learning is unsupported. Excel and statistics are example job gaps.
2. Expand **Claim verification** or **Interview rubric**, then follow an excerpt to its source. Open the transcript source to play the sample answer.
3. Select **Submit for mentor review**. Open **Mentor review**, select your sample, and inspect the editor. Select **Approve feedback**, then **Play approved feedback**. The original approved sample has a bundled offline clip. Edited text requires Nexus speech or a supported local speech engine.
4. Select **Attempt history** to compare the four dimensions between attempts. Use **New practice** for your own materials. Paste a transcript for offline analysis. For screenshots, copy visible evidence exactly. An unconfirmed screenshot excerpt can warrant weak evidence and a mentor can confirm the excerpt while reviewing.

The sample uses generated project graphics and the macOS Fred voice, a classic offline voice, for its two demo clips. The sample job description is synthetic. The equivalent resumes in `careerbridge/fixtures/resume-a.txt` and `resume-b.txt` differ only in labelled identity details and are checked in the test suite.

## Mentor access and storage

Copy `.env.example` to `.env` and set a long, random `CAREERBRIDGE_MENTOR_CODE` to review real submissions. The sample can be reviewed from its own browser without a code. Workspaces are tied to signed browser sessions, and only explicitly submitted attempts enter the shared mentor queue. To test the two roles, create a student attempt in one browser profile and unlock the queue in another.

SQLite stores attempts, sanitized text, normalized screenshots and validated audio. The application keeps the original document bytes out of storage. Sources and media are private to the student session until submission. Use this as a local or trusted pilot workspace. Protect shared deployment with HTTPS, `CAREERBRIDGE_HTTPS=1`, upstream user authentication and rate limiting. Set a retention policy before collecting student data. Back up or remove the data directory to retain or erase the workspace. Deleting cookies ends the browser’s access to its existing student attempts.

## Nexus AI

Navigate Labs documents the gateway origin and an OpenAI-compatible chat interface. Public materials verified for this build did not establish account-specific image, transcription or speech routes, model entitlements, or voice IDs. The supplied model suggestions are unverified. All operation paths and models default to empty. Offline report computation is deterministic and is labelled accordingly. [Nexus Unified API](https://nexusapi.navigatelabs.ai/) · [Navigate Labs Nexus AI](https://navigatelabs.ai/nexus)

1. Obtain an account key and the documented route, model and response shape for each operation from Model Hub or Navigate Labs. The included adapter expects compatible image chat, multipart transcription returning `text`, and speech returning WAV or MP3. If your account uses other contracts, adapt `careerbridge/nexus.py` to the documented interface.
2. Fill the relevant entries in `.env`. Routes must be relative to the verified Navigate Labs origin. The adapter does not forward redirects or inherit proxy settings.
3. Run `python -m careerbridge.check_nexus` or probe one operation with `python -m careerbridge.check_nexus vision`. The check sends only bundled synthetic data. Enable the corresponding `NEXUS_*_VERIFIED=1` after a passing probe and restart. Verify again after changing the configuration.
4. Each submission requires consent before sending an image or recording to Nexus. Speech requires approval and separate opt-in. This workspace had no credentials to validate live Nexus inference. Unit tests use a simulated transport to exercise the adapter contract.

## Scope of the reports

- A citation is an exact span in the displayed text with a source link and character offsets. For PDFs the extracted text shows page markers. Screenshot excerpts link to the original artifact as normalized for safe display. Mentor confirmation is required for a real screenshot to provide strong evidence. An unsupported label describes the submitted evidence.
- Each rubric dimension has four visible practice checks. The evaluator inspects transcript text and the prompt. Accent and appearance are outside the analysis. Common labelled identity fields and contact details are removed using local rules. Provide anonymized material because free-text redaction is best-effort.
- The matching vocabulary targets junior analytics. Phrase-based scoring can miss synonyms and context. Image analysis only extracts legible text, and PDFs must contain selectable text. There is no candidate ranking or hiring recommendation. Mentors can revise coaching and confirm screenshot evidence.
- Files are bounded by size, page or archive limits, pixel count, and audio duration. Screenshots are decoded and regenerated without metadata. Uploads are never served from a public directory.
