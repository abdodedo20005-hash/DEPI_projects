# Module A (ingest): what was built and what is left

Flow for one uploaded CV (`app/ingest/service.py`, called by `POST /applications/{id}/cv`):

1. `validate.py`  : empty / too large / extension / real file type / corrupt / password / scanned -> error code (HTTP 422).
2. `extract.py`   : text with pypdf (keeps Arabic in logical order) or python-docx; HIDDEN text (white or tiny) is removed and flagged.
3. `parse.py`     : LLM -> structured data. `raw_text` and `flags` are set by code. `injection.py` adds `possible_injection`.
4. `mask.py`      : blind screening: name, contacts, DOB/age, gender, marital/military status, location, institution, graduation years.
5. Stored in `candidate_profiles` (original = HR only, masked = what scoring may read), status applied -> parsed (or parse_failed).

Also: `duplicate_cv` flag (same file hash on another application), audit events without personal data,
`GET /applications/{id}/profile` for HR/admin (the original data needs `include_pii=true` and is audited).

Design decisions worth defending in the discussion
- The deterministic checks (injection rules, hidden-text detection, masking) never depend on the LLM they protect.
- Masking works on the parsed fields AND on the free text, with label-line removal and Egyptian gazetteers as a safety net.
- Governorate names are removed everywhere, even inside company names ("Suez Logistics" -> "[LOCATION] Logistics"): conservative on purpose.

Left for the owner of A
1. Choose the LLM (see docs/DECISIONS.md), then run `python -m evaluation.run_parse` and report skill recall/precision.
   Tune `SYSTEM_PROMPT` in `parse.py` (dev CVs first), and write the numbers in the PR.
2. Read `tests/ingest/` (about 140 tests) so you can explain every decision.
3. Extra ideas: OCR for scanned CVs (Tesseract), a bigger gazetteer, parsing of Arabic dates.
