# TenderMind

TenderMind helps a small business discover government tenders, extract eligibility requirements from tender PDFs, match them against a company profile, monitor chosen tenders for changes, and draft grounded bid proposals.

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Set environment variables:
   - `GEMINI_API_KEY`
   - `TAVILY_API_KEY`
3. Edit `tendermind/data/company.json` with your company profile.

## Running

Open two terminals in the `tendermind/` directory:

```bash
cd tendermind
python worker.py
```

```bash
cd tendermind
streamlit run app.py
```

## Testing

```bash
pytest
```
