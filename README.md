# DEPI projects

This repository holds two separate DEPI projects, one folder each. They share no code, no requirements file and no entry point, and each one runs on its own from its own folder.

| Folder | Project | What it is | How to run it |
| --- | --- | --- | --- |
| [`ShopAgent-AI/`](ShopAgent-AI/) | **ShopAgent-AI** | A conversational shopping assistant in Arabic and English over a product database: a tool-calling agent, policy retrieval, a cart, orders, PDF invoices and an admin dashboard. Streamlit. | `cd ShopAgent-AI`, `pip install -r requirements.txt`, then `python -m streamlit run app.py` |
| [`tawzeefai/`](tawzeefai/) | **TawzeefAI** | An HR screening system: CV upload, parsing and PII masking, rubric scoring with evidence for every point, six cooperating agents, policy Q&A with citations, interview booking and an audit log. FastAPI plus a web UI. | `cd tawzeefai`, `pip install -r requirements.txt`, then `python manage.py seed` and `python manage.py api` |

Each folder has its own README with the full setup steps, the tests and the evaluation commands.

**Single archive for submission:** `DEPI_Projects_Submission.zip` in this root holds both projects, in the two folders `ShopAgent-AI/` and `tawzeefai/`. It contains no `.git`, no caches and no virtual environments, and it adds nothing that is not already in those two folders.
DEPI_Projects_Submission.zip`، جواه المشروعين في فولدرين، وكل فولدر جواه README بخطوات التشغيل والاختبارات.
