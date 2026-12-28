# BubbleSheet Studio

A Streamlit instructor application adapted from the supplied `grading.py`. It uses MongoDB for persistent instructor accounts, courses, rosters, assessment configurations, and reviewed grades. Each instructor has a private workspace. It replaces the original desktop OpenCV review window and local CSV append workflow with a browser-based workflow.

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
   REGISTRATION_CODE = "your-long-unique-registration-code"
   # Optional: retain the original shared password only to claim older courses.
   INSTRUCTOR_PASSWORD = "your-previous-shared-instructor-password"
   ```

   For local MongoDB, the URI may be something like `mongodb://localhost:27017` if local authentication and network settings allow it. You can instead set these same keys as environment variables. Never commit secrets or share a connection URI containing credentials.
6. Start the app:

   ```bash
   streamlit run app.py
   ```

## Streamlit Community Cloud deployment

- Make a **private** Git repository and upload the extracted source files (not the ZIP itself). Include `requirements.txt` and `.streamlit/config.toml`. Do **not** upload your actual `.streamlit/secrets.toml`.
- Deploy `app.py` as the entry point from your repository. Set the values above in the app's Secrets settings. Make sure the app host can reach your MongoDB deployment.
- Restrict app access to approved instructors. Each instructor creates an account with their name, email, a personal password (12–256 characters), and the shared **registration code**. The registration code controls new account creation; it is not a login password. Use a distinct, strong code of at least 12 characters. Remove it or rotate it to close or limit registration; registered instructors can still sign in.
- Account passwords are stored only as salted PBKDF2-SHA256 hashes. All course queries are scoped to the logged-in instructor, and roster/grade writes enforce ownership. Instructors can create identical course names independently. Each login is a server-side session; signing out clears its state. This version does not include email verification, account recovery, institutional SSO, MFA, or a centralized admin account-management screen. For actual student records, use institution-approved hosting and access restrictions.

### Upgrading the previous single-instructor version

**Back up your database before upgrading.** Upload the new source files together (`app.py`, `accounts.py`, and `database.py`); do not run the older single-password app alongside this version. Keep the same MongoDB database name and URI to preserve existing records. Set `REGISTRATION_CODE` to a new secret, distinct from the old `INSTRUCTOR_PASSWORD`. Leave the old password in Secrets temporarily if you have existing data.

On startup, the app creates instructor accounts and a course-ownership index. It replaces the old global unique `name_1_term_1` course index with an instructor-scoped unique index. No course, roster, assessment or grade document is deleted. The database user needs permission to create and drop indexes. Existing courses without an owner are hidden from all new accounts. The original administrator should create/sign into their individual account, open Courses & rosters, expand **Import courses from the previous single-instructor version**, enter the old shared password, and confirm authorization. Claiming links all still-unowned courses to that account while preserving original course IDs and associated data. Claim before creating same-name courses; conflicting ones remain unassigned. No new account automatically inherits older student data. After verifying the claimed records, remove `INSTRUCTOR_PASSWORD` from Secrets to disable legacy claiming. Share only the new registration code with other approved instructors.

## Instructor workflow

### 0. Instructor account

Select **Create account**, enter your name and email, choose a secure personal password, and enter the administrator-provided registration code. Once registered, use your email and password to sign in. Your courses and grade records are not shared with other instructor accounts.

### 1. Courses & rosters

Create a course, including its term/section. Upload a CSV or `.xlsx` roster and map the student ID, name (full or separate columns), and optional email fields. Canvas-style column names are recognized as suggestions. Review the preview before importing.

- The stable student ID is the unique key within each course, not the student name.
- Reimporting updates existing IDs and adds new ones. It does not delete students who are absent from the new file.
- Leading zeros in CSV text are preserved. In Excel, an ID must actually be stored as text if leading zeros are significant; formatting an already-numeric value is not sufficient.
- `sample_roster.csv` shows the expected format. The app supports explicit column mapping, so the original field names need not match the sample.

### 2. Assessments

The original **BubbleSheet Studio 100-question form** is included under `templates/`. Select **BubbleSheet Studio · 100 questions** (the default) in Assessments and download its printable PDF. The US Letter form has 100 A-E rows in four columns, five separate version bubbles (A-E), handwritten student/course fields, four solid alignment squares and an orientation bar. Print in portrait at 100% / Actual size. Scan full upright pages with all four squares and the bar visible. Built-in geometry is pre-calibrated: no uploaded blank template, contour-based row calibration, or manual confirmation of template rows is required. Use only the first N questions when the key has N answers, and leave the remaining questions blank. The built-in form uses local-background-corrected interior bubble fill and excludes printed outlines. Its answer key version labels must be A, B, C, D or E. **Choose the built-in form rather than uploading its PDF as a custom blank sheet.** The two modes have different detectors.

Select a course and enter a title, a primary version name, and A–E answer key. Paste a compact or spaced key, or upload the original script's JSON answer list. Additional versions go in the optional field, one per line (e.g. `B: D C A B E`). All versions must have equal question counts and use the same answer sheet layout.

For other answer sheets, select **Upload a custom blank sheet** and upload a **blank**, full, upright scan of your answer sheet (PNG, JPEG, TIFF or single-page PDF). For custom templates, the detector identifies four corner markers and five-choice answer rows in column-major order, defaulting to four columns as in the supplied script. Inspect the calibration preview, adjust the column count and bubble width limits if necessary, and confirm the detected numbers match the printed question order. Only the first N rows are graded, where N is the key length. Save the assessment.

Assessments are saved with a fixed answer key and calibration. To revise a saved key or layout, create a new assessment title. This avoids silently altering existing grades; editing and mass regrading are not implemented in this version.

### 3. Grade scans

Upload multiple images or a PDF with one response sheet per page. Load the batch, then select a sheet. The app aligns it to the template, detects selected bubbles, and displays the annotated scan. Orange boxes indicate ambiguous or weak selections. The reading uses the original adaptive threshold/fill-gap concept, with the blank template's printed outline subtracted from each bubble's fill measurement. Blank and potentially double-marked rows are flagged. If marker alignment fails, manual transcription is available from a readable image.

- Pick the roster student. The selection list only contains students without a saved grade for this assessment; graded students are not deleted from the roster and remain available when grading other assessments. If a single-image filename stem exactly matches one ungraded student ID or name, the student is suggested; otherwise selection is manual. A multi-page PDF requires manual assignment per page. No handwritten name or ID OCR is attempted.
- The Studio form automatically suggests the test version if one version bubble is confidently filled and matches an assessment key. The instructor must verify it. Blank, multiple, or unknown version marks require manual selection when multiple keys are configured; if there is just one key and the mark is blank, it defaults to the sole key. Custom-template assessments still require manual version selection. The app stores the automatic version and confidence measurements alongside the reviewed key version.
- Review every answer and edit the Response column, including Blank where appropriate.
- Confirm the review and select **Save reviewed grade**. The student immediately disappears from the ungraded dropdown and the app automatically advances to the next unsaved sheet. If you skipped a previous sheet, it returns to that sheet after the later ones are finished. Use **Previous** and **Next** or the response-sheet selector to move between scans; review drafts remain in the current batch. A saved sheet can be reopened using Previous: its student is locked, and an explicit confirmation is required to update its grade. The database enforces one grade per assessment/student. The roster remaining count and scan-batch progress are tracked separately.
- Original detected responses, corrected responses, confidence flags, answer-key snapshot and score are stored in MongoDB. Raw scans are held in the current browser session's server-side state, not uploaded to the database. The app stores their filename and SHA-256 hash. Clearing or replacing the batch, signing out, or ending the session can discard unsaved review work. Upload smaller batches (e.g. 20–40 pages) on limited-memory hosting.

### 4. Results & export

Select the course and assessment. See grades, ungraded students, the class mean, and question-by-question accuracy. The grade summary CSV includes student ID, name, version, total score, maximum points, and percent. The detailed CSV contains grouped `Q1 Response`, `Q1 Answer`, `Q1 Points`, `Q2 Response`, `Q2 Answer`, `Q2 Points`, etc. A separate question-by-question CSV has one row per student per question. Select a student to view or download an individual question report containing Question, Response, Answer, Points, and overall grade information. Reports use the final reviewed response and the saved key for that student’s test version, not the automatically detected response; blank marks appear as `Blank`. Each question is worth one point (1 if correct, 0 if incorrect/blank). Original detection and review flags are available in a separate expander. These are standard CSV files, not a guaranteed Canvas gradebook-import schema; map them to your own LMS export format if required.


#### Interactive assessment insights

In Results & export, choose a course and assessment. The dashboard includes class mean, median, score standard deviation, score distribution, and KR-20 internal consistency. Select a version or pool by position. If versions change the question order/content, use the version filter; pooling question positions is meaningful only for aligned items. The app does not infer a shared item identity across differently ordered tests. All analyses use saved grades, final reviewed responses and stored points. Roster students whose grades have not yet been saved are excluded; a reviewed blank is a not-attempted response, and incomplete records are shown separately as unavailable.

Click a bar in the stacked question chart or a row in the item-statistics table, or use **Question to inspect**. Each question has live Correct, Incorrect, Not attempted and (if necessary) Unavailable student groups, response/key/points, exam score and score on other items. Download the selected question’s student groups or the full assessment’s item statistics CSV. Use results to plan follow-up review or identify common misconceptions; names remain visible only within the instructor’s own course.

- **Item difficulty / facility:** proportion correct out of all valid reviewed sheets, including reviewed blanks. Heuristic labels are hard (<30%), moderate (30% to under 80%) and easy (80% or more). Also displays accuracy among attempts, omission rate and 95% Wilson interval.
- **Corrected point-biserial:** correlation of the item's stored binary score with total points on every other item, avoiding part–whole correlation. Requires at least five valid pairs with variation in both scores. Negative discrimination warrants examination of the key/content or wording.
- **Upper/lower discrimination:** difference in proportions correct between the upper and lower approximately 27% of performers ranked by other-question scores; include ties and suppress estimates if groups overlap or fewer than eight eligible students are available.
- **Distractor analysis:** version-specific counts, share of valid responses and mean other-question percentage among students choosing each option A–E or blank; correct options and distractors are distinguished. A common wrong answer suggests an item to investigate, not proof of a misconception.
- **KR-20:** binary-score internal consistency, estimated on the complete-response cohort with at least five students, at least two questions and nonzero total-score variance. View KR-20 with the selected question removed using the same cohort. Negative or unavailable values are possible. An estimate alone does not establish validity or justify deleting a question.

Small cohorts are labeled exploratory. The application computes descriptive diagnostics, not automated grade changes, and does not infer mastery, detect cheating, or predict future performance. No database migration or additional secrets are needed for these analytics.

## Database layout

| Collection | Purpose | Unique index |
| --- | --- | --- |
| `instructors` | Instructor account and salted password hash | `email` |
| `courses` | Instructor-owned course and term/section | `instructor_id`, `name`, `term` |
| `students` | Course-specific student roster | `course_id`, `student_id` |
| `assessments` | Keys by version, calibration, thresholds | `course_id`, `title` |
| `grades` | Reviewed responses and scoring details | `assessment_id`, `student_id` |

MongoDB provides persistence across app restarts. The database account needs permission to read/write its collections and create their indexes. A roster import uses individual upserts; if a database interruption occurs mid-import, resume with the same file to finish the idempotent upserts. Local application passwords protect the app UI, while MongoDB credentials protect the database independently. Back up your database using institution-approved methods.

## Built-in form validation and editing

`studio_template.py` freezes the original form geometry, and `generate_template.py` regenerates the same vector PDF and 200 dpi PNG (developer-only ReportLab dependency). Keep the PDF, PNG and geometry file synchronized, and assign a new format ID when changing positions. Automated tests cover the printable form, all 100 responses, blank/multiple version marks, resized and rotated scans, PDF-rendered marks and the saved assessment workflow. Print and validate physical scans before grading real exams. The built-in template does not OCR handwritten student names or IDs; use the roster dropdown as before.

## Try the included synthetic test first

Create a course, upload `sample_roster.csv`, create a custom-template assessment using `demo/blank_template.png` and `sample_key.json`, and grade `demo/001234.png` and `demo/001235.png`. The synthetic sheet has 20 detected rows; the sample key grades the first 10. The first example is intentionally correct and the second contains a few incorrect and blank responses. The demo is synthetic and is **not** an official Gradescope form.

## Testing and limitations

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

Core tests use synthetic answer sheets and an in-memory MongoDB mock. The supplied file did not include an actual blank template, student response scans, or MongoDB credentials. Before using real exam grades, calibrate and validate the app against several actual sheets (blank, faint, double-marked and filled), verify answer order, and review all results manually. The four-corner triangle/square detector expects visible markers, five choices per question, and upright pages of the same template. TIFF is treated as a single image; use PDF for multipage scans. The application is not yet tested against a live MongoDB deployment.

## MongoDB connection troubleshooting (Community Cloud)

If startup fails, the app displays the failed step and a safe diagnostic code, rather than printing credentials or the original database error. Report the **diagnostic code** and **failed step** if you need help; never send the complete connection URI or password.

| Diagnostic | What to check |
| --- | --- |
| `MONGO-NETWORK` | Atlas network access for the current [Streamlit Community Cloud outbound IP addresses](https://docs.streamlit.io/deploy/streamlit-community-cloud/status#ip-addresses), cluster availability and hostname |
| `MONGO-AUTH` | Atlas database user, database password, URL-encoding and authentication settings |
| `MONGO-PERMISSION` | `readWrite` access to the configured database, including index creation |
| `MONGO-URI`, `MONGO-CONFIG`, `MONGO-DNS` | Copy the current Atlas Drivers URI; replace placeholders and check cluster DNS and status |
| `MONGO-TLS` | TLS connection and certificate configuration; never disable certificate verification |
| `MONGO-DB-NAME` | `MONGODB_DATABASE` value |
| `MONGO-DUPLICATES`, `MONGO-INDEX-CONFLICT`, `MONGO-INDEX` | Database connection succeeded, but index setup did not; inspect existing records, index definitions and permissions before making changes |

The app does not delete records automatically. During the one-time multi-instructor upgrade it replaces only the old global course-name/term index with its owner-scoped counterpart. After editing Atlas settings or Streamlit Secrets, reboot the app and try connecting again. A successful login to Atlas in your web browser is not sufficient evidence that the cloud-hosted app has database access.
