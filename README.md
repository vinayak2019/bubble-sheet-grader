# BubbleSheet Studio

A Streamlit instructor application adapted from the supplied `grading.py`. It uses MongoDB for persistent courses, rosters, assessment configurations, and reviewed grades. It replaces the original desktop OpenCV review window and local CSV append workflow with a browser-based workflow.

## Quick start (local)

1. Install Python 3.11 or 3.12. Extract the ZIP and open a terminal **inside the `streamlit_omr` folder**.
2. Create and activate a virtual environment:

   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS/Linux:
   source .venv/bin/activate
   ```

3. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

4. Configure MongoDB. Use your own MongoDB deployment (Atlas or self-hosted). Create a database user with read/write access to the application's database, allow connections from the app host, and obtain its connection URI. The app creates collections and unique indexes on first successful connection. For Atlas, URL-encode special characters in the database password; do not expose the cluster broadly unless your institution permits the network arrangement.
5. Copy `.streamlit/secrets.toml.example` to `.streamlit/secrets.toml`, then replace its values:

   ```toml
   MONGODB_URI = "mongodb+srv://YOUR_USER:YOUR_ENCODED_PASSWORD@YOUR_CLUSTER.mongodb.net/?retryWrites=true&w=majority"
   MONGODB_DATABASE = "bubble_grading"
   INSTRUCTOR_PASSWORD = "your-long-unique-instructor-password"
   ```

   For local MongoDB, the URI may be something like `mongodb://localhost:27017` if local authentication and network settings allow it. You can instead set these same three keys as environment variables. Never commit secrets or share a connection URI containing credentials.
6. Start the app:

   ```bash
   streamlit run app.py
   ```

## Streamlit Community Cloud deployment

- Make a **private** Git repository and upload the extracted source files (not the ZIP itself). Include `requirements.txt` and `.streamlit/config.toml`. Do **not** upload your actual `.streamlit/secrets.toml`.
- Deploy `app.py` as the entry point from your repository. Set the three values above in the app's Secrets settings. Make sure the app host can reach your MongoDB deployment.
- Restrict access to approved instructors. This app has a single shared instructor login, not institution-level SSO, instructor-specific permissions, or multifactor authentication. For actual student records, use hosting and access controls approved by your college; consider institutional SSO before production use.

## Instructor workflow

### 1. Courses & rosters

Create a course, including its term/section. Upload a CSV or `.xlsx` roster and map the student ID, name (full or separate columns), and optional email fields. Canvas-style column names are recognized as suggestions. Review the preview before importing.

- The stable student ID is the unique key within each course, not the student name.
- Reimporting updates existing IDs and adds new ones. It does not delete students who are absent from the new file.
- Leading zeros in CSV text are preserved. In Excel, an ID must actually be stored as text if leading zeros are significant; formatting an already-numeric value is not sufficient.
- `sample_roster.csv` shows the expected format. The app supports explicit column mapping, so the original field names need not match the sample.

### 2. Assessments

Select a course and enter a title, a primary version name, and A–E answer key. Paste a compact or spaced key, or upload the original script's JSON answer list. Additional versions go in the optional field, one per line (e.g. `B: D C A B E`). All versions must have equal question counts and use the same answer sheet layout.

Upload a **blank**, full, upright scan of your answer sheet (PNG, JPEG, TIFF or single-page PDF). The detector identifies four corner markers and five-choice answer rows in column-major order, defaulting to four columns as in the supplied script. Inspect the calibration preview, adjust the column count and bubble width limits if necessary, and confirm the detected numbers match the printed question order. Only the first N rows are graded, where N is the key length. Save the assessment.

Assessments are saved with a fixed answer key and calibration. To revise a saved key or layout, create a new assessment title. This avoids silently altering existing grades; editing and mass regrading are not implemented in this version.

### 3. Grade scans

Upload multiple images or a PDF with one response sheet per page. Load the batch, then select a sheet. The app aligns it to the template, detects selected bubbles, and displays the annotated scan. Orange boxes indicate ambiguous or weak selections. The reading uses the original adaptive threshold/fill-gap concept, with the blank template's printed outline subtracted from each bubble's fill measurement. Blank and potentially double-marked rows are flagged. If marker alignment fails, manual transcription is available from a readable image.

- Pick the roster student. If a single-image filename stem exactly matches one student ID or name, the student is suggested; otherwise selection is manual. A multi-page PDF requires manual assignment per page. No handwritten name or ID OCR is attempted.
- Choose the correct exam version; versions are not automatically detected.
- Review every answer and edit the Response column, including Blank where appropriate.
- Confirm the review and save. One saved grade per assessment/student is enforced; replacing it requires explicit confirmation.
- Original detected responses, corrected responses, confidence flags, answer-key snapshot and score are stored in MongoDB. Raw scans are held in the current browser session's server-side state, not uploaded to the database. The app stores their filename and SHA-256 hash. Clearing or replacing the batch, signing out, or ending the session can discard unsaved review work. Upload smaller batches (e.g. 20–40 pages) on limited-memory hosting.

### 4. Results & export

Select the course and assessment. See grades, ungraded students, the class mean, and question-by-question accuracy. The grade summary CSV includes student ID, name, version, total score, maximum points, and percent. The detailed CSV also contains Q1–QN correctness (1/0) and the selected answers. Inspect a saved student's automatic and reviewed responses. These are standard CSV files, not a guaranteed Canvas gradebook-import schema; map them to your own LMS export format if required.

## Database layout

| Collection | Purpose | Unique index |
| --- | --- | --- |
| `courses` | Course and term/section | `name`, `term` |
| `students` | Course-specific student roster | `course_id`, `student_id` |
| `assessments` | Keys by version, calibration, thresholds | `course_id`, `title` |
| `grades` | Reviewed responses and scoring details | `assessment_id`, `student_id` |

MongoDB provides persistence across app restarts. The database account needs permission to read/write its collections and create their indexes. A roster import uses individual upserts; if a database interruption occurs mid-import, resume with the same file to finish the idempotent upserts. Local application passwords protect the app UI, while MongoDB credentials protect the database independently. Back up your database using institution-approved methods.

## Try the included synthetic test first

Create a course, upload `sample_roster.csv`, create an assessment using `demo/blank_template.png` and `sample_key.json`, and grade `demo/001234.png` and `demo/001235.png`. The synthetic sheet has 20 detected rows; the sample key grades the first 10. The first example is intentionally correct and the second contains a few incorrect and blank responses. The demo is synthetic and is **not** an official Gradescope form.

## Testing and limitations

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Core tests use synthetic answer sheets and an in-memory MongoDB mock. The supplied file did not include an actual blank template, student response scans, or MongoDB credentials. Before using real exam grades, calibrate and validate the app against several actual sheets (blank, faint, double-marked and filled), verify answer order, and review all results manually. The four-corner triangle/square detector expects visible markers, five choices per question, and upright pages of the same template. TIFF is treated as a single image; use PDF for multipage scans. The application is not yet tested against a live MongoDB deployment.
