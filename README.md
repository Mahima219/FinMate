# FinMate — AI Personal Financial Chief of Staff

Phase 1: core dashboard + SQLite database.
Phase 2: AI Receipt Scanner + Voice Input (Gemini 2.5 Flash).

Python Flask backend, single-file HTML/Tailwind frontend.

## Folder structure

```
finmate/
├── app.py              # Flask backend: DB, routes, AI helpers
├── finmate.db          # SQLite database (created automatically on first run)
├── requirements.txt    # Python dependencies
├── .env                # Your API keys (create from .env.example — DO NOT COMMIT)
├── .env.example        # Template for .env
├── README.md
└── templates/
    └── index.html      # The whole dashboard (Tailwind CDN + Lucide icons)
```

## Run it on Windows

**Step 0** — Check Python is installed (need 3.10+). If missing, install from https://www.python.org/downloads/ and tick **"Add python.exe to PATH"** during setup.

```powershell
python --version
```

**Step 1** — Open PowerShell and create the project folder + virtual environment:

```powershell
cd C:\Users\%USERNAME%\Desktop
mkdir finmate
cd finmate
python -m venv venv
```

**Step 2** — Activate the virtual environment:

```powershell
.\venv\Scripts\activate
```

You should see `(venv)` at the start of your prompt. If PowerShell blocks scripts, run once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` and try again.

(Or use CMD: `venv\Scripts\activate.bat`)

**Step 3** — Install dependencies:

```powershell
pip install -r requirements.txt
```

**Step 4** — Create your `.env` file from the example:

```powershell
copy .env.example .env
```

Then open `.env` in Notepad and paste your Gemini API key:

```
GEMINI_API_KEY=your_actual_key_here
```

**Get a free key:** https://aistudio.google.com/apikey → Create API Key → copy.

**Step 5** — Put the project files in place:
- `app.py`, `requirements.txt`, `.env`, `.env.example` in the `finmate` folder
- `index.html` inside a `templates` subfolder

**Step 6** — Start the server:

```powershell
python app.py
```

**Step 7** — Open **http://127.0.0.1:5000** in your browser. The SQLite database and 10 demo transactions are created automatically on first run.

To reset the demo data later: stop the server (Ctrl+C), delete `finmate.db`, and start again.

---

## Phase 2 Features — How to test

### 🧾 Scan Receipt (AI Receipt Scanner)

1. Click **"Scan Receipt"** in the header (or the scan icon on mobile).
2. Drag & drop a receipt photo (JPG, PNG, WebP, max 10 MB) or click to browse.
3. Preview appears — click **"Scan & Save"**.
4. You'll see *"Scanning receipt with Gemini AI..."* spinner.
5. On success: toast says *"Receipt saved — Added [Merchant] ₹[Amount]"*, KPIs and transaction list refresh automatically.
6. On error: clear message like *"AI could not read the receipt. Try a clearer photo."* with a **Try another image** button.

**Test with:** Any clear receipt photo — Swiggy/Zomato order, grocery bill, fuel receipt, electricity bill, etc.

### 🎙️ Voice Input (Hindi + English)

1. Click **"Voice Input"** in the header (or the mic icon on mobile).
2. Choose language: **English (India)** or **Hindi (India)**.
3. Click the big **green mic button** — it pulses while listening.
4. Speak naturally, e.g.:
   - *English:* "I spent 200 rupees on momos"
   - *Hindi:* "Maine 500 rupay petrol pe kharch kiye"
   - *Mixed:* "Zomato pe 350 kharch kiya"
5. Live transcript appears. When done, click **"Save Expense"**.
6. You'll see *"Saving with AI..."* then toast *"Voice expense saved — Added [Title] ₹[Amount]"* with dashboard refresh.
7. On error: *"Could not start microphone. Check permissions."* or *"Speech recognition not supported in this browser."*

**Requirements:** HTTPS or `localhost` (browser mic permission), Chrome/Edge/Firefox/Safari (not all mobile browsers support Web Speech API fully).

---

## What each piece does

- **app.py** — creates `finmate.db` on first run, seeds 10 demo transactions, calculates KPIs, serves dashboard, handles `/add`, `/api/scan-receipt`, `/api/voice-expense`.
- **Gemini AI helpers** — `parse_receipt_with_gemini()` and `parse_voice_with_gemini()` send image/text to `gemini-2.5-flash` with strict JSON prompts; `validate_and_normalize_tx()` ensures safe DB writes.
- **templates/index.html** — dark fintech dashboard with three modals: Add Expense (manual), Scan Receipt (drag-drop + AI), Voice Input (Web Speech API + language toggle).
- **finmate.db** — single-file SQLite. All data persists between restarts.
- **.env** — holds your `GEMINI_API_KEY` (never committed).

---

## Phase roadmap

- **Phase 1** ✅ — Dashboard, KPIs, transactions, AI Action Queue (simulated)
- **Phase 2** ✅ — AI Receipt Scanner, Hindi/English Voice Input
- **Phase 3** 🔲 — Affordability Simulator
- **Phase 4** 🔲 — Real AI agent execution (email automation, API actions)

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| `ModuleNotFoundError: flask` | Run `pip install -r requirements.txt` inside the activated venv |
| `ModuleNotFoundError: google.genai` | Same — `pip install -r requirements.txt` |
| `ModuleNotFoundError: dotenv` | Same |
| "Speech recognition not supported" | Use Chrome/Edge on desktop; Safari on macOS; not all mobile browsers |
| Mic permission denied | Click the 🔒 lock icon in address bar → allow Microphone for `localhost` |
| AI returns "Could not read" | Use a clearer, well-lit photo; crop to just the receipt |
| KPIs don't update after scan/voice | The page auto-reloads; if not, press F5 |
| `.env` not loading | Ensure `.env` is in the same folder as `app.py` (not in `templates/`) |

---

## Security notes

- **Never commit `.env`** — it's in `.gitignore` by convention.
- API key is only read server-side; never sent to the browser.
- File uploads are validated for MIME type and size (10 MB max).
- All user inputs go through `validate_and_normalize_tx()` before DB write.
- `debug=True` is for dev only — disable in production.