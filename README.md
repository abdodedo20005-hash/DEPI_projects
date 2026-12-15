# DEPI projects

This repository holds two separate DEPI projects, one folder each. They share no code, no requirements file and no entry point, and each one runs on its own from its own folder.

| Folder | Project | What it is | How to run it |
| --- | --- | --- | --- |
| [`ShopAgent-AI/`](ShopAgent-AI/) | **ShopAgent-AI** | A conversational shopping assistant in Arabic and English over a product database: a tool-calling agent, policy retrieval, a cart, orders, PDF invoices and an admin dashboard. Streamlit. | `cd ShopAgent-AI`, `pip install -r requirements.txt`, then `python -m streamlit run app.py` |
| [`tawzeefai/`](tawzeefai/) | **TawzeefAI** | An HR screening system: CV upload, parsing and PII masking, rubric scoring with evidence for every point, six cooperating agents, policy Q&A with citations, interview booking and an audit log. FastAPI plus a web UI. | `cd tawzeefai`, `pip install -r requirements.txt`, then `python manage.py seed` and `python manage.py api` |

Each folder has its own README with the full setup steps, the tests and the evaluation commands.

**Single archive for submission:** `DEPI_Projects_Submission.zip` in this root holds both projects, in the two folders `ShopAgent-AI/` and `tawzeefai/`. It contains no `.git`, no caches and no virtual environments, and it adds nothing that is not already in those two folders.

### بالعربي

الريبو ده فيه مشروعين منفصلين خالص، كل واحد في فولدر لوحده، وكل واحد ليه كوده وملف المتطلبات بتاعه ومشغّله الخاص، ومفيش أي حاجة مشتركة بينهم:

- **`ShopAgent-AI/`**: مساعد تسوق بالمحادثة عربي وإنجليزي، بيدور على المنتجات ويقارن ويحط في السلة، وبيرد على أسئلة الاسترجاع والضمان من ملف السياسة مع ذكر المصدر، والأوردر بيتأكد بزرار واحد وبعدها بتتعمل فاتورة PDF، وفيه صفحة أدمن للستوك.
- **`tawzeefai/`**: نظام توظيف، بيرفع الـ CV ويحلله ويخفي البيانات الشخصية، ويقيّم المرشح بدرجات مع دليل على كل نقطة، وفيه ستة agents شغالين مع بعض، ومساعد للسياسات بيجاوب من مستندات الشركة ويذكر المصدر، وحجز مقابلات، وسجل تدقيق.

الملف الواحد اللي بيتسلّم على الـ LMS هو `DEPI_Projects_Submission.zip`، جواه المشروعين في فولدرين، وكل فولدر جواه README بخطوات التشغيل والاختبارات.
