# شرح الـ Multi-Agent Layer (للمناقشة)

الملف ده شرح بالعربي لكل اللي اتغير في مشروع التخرج، تقدر تقرأه قبل المناقشة أو تفتحه معاك.

## 1. الفكرة في سطر واحد

قبل كده كان فيه "orchestrator" بالاسم بس، وهو في الحقيقة سلسلة خطوات ثابتة: score وبعدين route. دلوقتي بقى فيه **ستة agents**، كل واحد له دور، و prompt، وأدوات (tools) بيقرأ بيها، و output متحدد بـ Schema، وفوقيهم **Orchestrator** هو اللي بينادي، بيجمع، وبيقرر.

## 2. كل agent بيعمل إيه

| الـ Agent | بيسأل إيه | الأدوات اللي معاه | بيرجع إيه |
|---|---|---|---|
| **Parser** | إيه اللي في الـ CV ده؟ | `read_masked_profile` | ملخص + مهارات + سنين الخبرة + مستوى (junior/mid/senior) |
| **Screening** | الـ CV ده آمن وصادق إننا نقيّمه أوتوماتيك؟ | `read_profile_flags`, `scan_text_for_hidden_instructions`, `is_duplicate_cv` | clean أو suspicious + أسماء الإشارات |
| **Ranking** | مدى ملاءمة المرشح للوظيفة، وإيه الخطوة الجاية؟ | `read_rubric_score`, `read_job_requirements`, `shortlist_threshold` | fit + توصية: shortlist أو hr_review + أسباب |
| **Bias Auditor** | هل الإخفاء (masking) نجح، والتوصية مبنية على حاجات تخص الشغل بس؟ | `list_identity_fields`, `find_identity_leaks`, `read_rubric_score` | درجة خطور ‎low/medium/high‎ + توصية |
| **Policy** | سياسة الشركة نفسها تسمح بالقرار ده؟ | `search_policy` (RAG على `data/knowledge/policy`) | checked / compliant + المصادر |
| **Orchestrator** | مين يشتغل إمتى، وإيه اللي مسموح للردود إنها تغيّره؟ | الخمسة agents + `can_transition` + audit | القرار النهائي: shortlisted أو hr_review |

## 3. ليه ده multi-agent ومش pipeline؟

في أي pipeline عادي، الخطوات بتحصل بنفس الشكل مهما كانت نتيجة الخطوة اللي قبلها. هنا القرار بيتغير حسب رد كل agent:

- لو **Screening** قال `suspicious`، الطريق نفسه بيتغير: Ranking و Bias و Policy مابيشتغلوش خالص، والـ CV مابيتقيّمش.
- لو **Ranking** قال `hr_review` رغم إن الدرجة فوق الـ threshold، الحالة بتروح لمراجعة بشرية.
- لو **Bias** أو **Policy** طلبوا مراجعة بشرية، الحالة بتروح لمراجعة بشرية.
- وكل agent له أدواته الخاصة و output خاص بيه، فمفيش agent يقدر يستخدم معلومات مش مسموح له بيها: Ranking مابيشوفش بيانات الهوية، و Bias مابيغيّرش الدرجة.

كمان كل agent بيشتغل بنفس الأربع خطوات (`app/agents/base.py`): بيجمع الأدلة بأدواته، يبعت prompt بتاعه، الموديل يرد JSON متحقق منه بـ Pydantic، ولو مفيش موديل أو الرد غلط بيرجع لقاعدة ثابتة (deterministic rule) بنفس الشكل.

## 4. إزاي الـ Orchestrator بيوقف حالة مشبوهة

الترتيب: `load → Parser → Screening → screened → (halt) → hr_review`، ولو الحالة نضيفة: `Ranking → Bias → Policy → decide → shortlisted | hr_review`.

القاعدة مكتوبة في **الكود** مش في الـ prompt:

```python
signals = sorted(set(report.output.get("signals") or []) | (REVIEW_FLAGS & set(state["profile_flags"])))
```

يعني أي flag جاي من الـ database (`possible_injection`, `hidden_text`, `duplicate_cv`) بيتحسب حتى لو الموديل قال "clean". الموديل يقدر يزوّد إشارة، لكن مايقدرش يشيل واحدة.

النتيجة على CV 73 (فيه injection) في الديمو:

```
screening: verdict: suspicious, signals: [hidden_text, possible_injection]
HALTED by the orchestrator: ['hidden_text', 'possible_injection']
ranking, bias and policy never ran
RESULT: hr_review, score not scored
```

يعني الـ CV المشبوه مابيتقرأش كطلب توظيف خالص، ومابيتحسبلوش Score، ومفيش أي تعليمات مكتوبة جواه وصلت لـ agent بياخد قرار.

## 5. القواعد اللي مش بتتغير (Hard rules)

1. الـ pipeline **مايرفضش** حد أبدًا. الحالات النهائية بس `shortlisted` و `hr_review`. الرفض لـ HR فقط، ولازم سبب مكتوب.
2. كل تغيير حالة بيمشي على `app.status.can_transition` وبيتكتب في `status_history` وفي الـ audit log.
3. CV عليه flag أو duplicate مايتحطش في الـ shortlist أوتوماتيك، ومابيتقيّمش أصلًا.
4. كل الخطوات في transaction واحدة: يا كله بيتسجل يا مفيش حاجة.
5. الدرجة الرقمية بتيجي من الـ rubric في الكود (`app/scoring/score.py`)، مش من الموديل. الـ Ranking agent بيشرح الدرجة، مايصنعهاش.
6. Bias agent بيشوف **أسماء** الحقول (governorate, university, ...) مش القيم، فمفيش بيانات شخصية بتوصل لـ prompt أو لـ audit.

## 6. لو مفيش مفتاح LLM

كل agent بيرجع لقاعدته الثابتة، والـ pipeline بيكمل عادي. وكل تقرير فيه `used_llm: true/false`، والديمو بيطبع `[llm]` أو `[rule]` جنب كل agent، فمستحيل حد يفتكر إن اللي شغال موديل وهو مش شغال.

## 7. الملفات اللي اتغيرت أو اتضافت

**جديد في `app/agents/`:**

- `reports.py`: الـ output المتوقع من كل agent (Pydantic models) + `AgentReport`.
- `prompts.py`: prompt لكل agent.
- `tools.py`: الأدوات اللي الـ agents بتناديها (قراءة بس، مفيش كتابة في الداتابيز).
- `base.py`: الـ Agent الأساسي (tools ← prompt ← model ← fallback).
- `parser_agent.py`, `screening_agent.py`, `ranking_agent.py`, `bias_agent.py`, `policy_agent.py`: الخمسة agents.
- `orchestrator.py`: الترتيب، قواعد الإيقاف، والكتابة في الداتابيز (الـ agent السادس).

**اتعدّل:**

- `app/agents/graph.py`: بقى بيوصل الستة agents في الـ graph، وفضل شغال بـ LangGraph ولما LangGraph مش موجود (نفس الـ nodes في loop عادي)، وضفت `run_application_pipeline_traced` اللي بترجع تقارير كل agent.
- `app/routers/applications.py`: endpoint جديد `GET /applications/{id}/agents` لـ HR/admin يشوف تقارير الـ agents.
- `manage.py`: أمر جديد `python manage.py agents`.
- `scripts/agents_demo.py`: سكربت الديمو.
- `README.md` (قسم جديد "5. The six agents")، `docs/MULTI_AGENT.md`، `docs/ROADMAP.md` (وحدة M)، `CHANGELOG.md`.

**جديد في `tests/`:**

- `tests/agents/test_agents.py`: 16 اختبار للـ agents الستة: schema كل agent، الـ fallback، إن موديل بيقول "clean" مايقدرش يشيل flag، إن الحالة المشبوهة مابتتقيمش، إن Ranking مايقدرش يعمل shortlist لحالة ضعيفة، إن الـ audit مفيهوش بيانات شخصية، والـ endpoint.

## 8. إزاي تجربها في المناقشة

```bash
python manage.py agents        # 3 حالات: قوي، ضعيف، وفيه injection، من غير أي مفتاح
python manage.py test          # 514 اختبار
python manage.py api           # وبعدين افتح http://localhost:8000/
```

ولو عايز الـ LLM الحقيقي شغال: حط المفتاح في `.env` (`LLM_PROVIDERS=groq,gemini`) وشغّل `python manage.py agents` تاني، وهتلاقي `[llm]` جنب اسم كل agent بدل `[rule]`.

## 9. إيه اللي لسه محتاج حاجة منك

- **الموديل الحقيقي**: أنا جربت الستة agents بالـ fake provider وبموديل وهمي بيرد بـ JSON صح، والتستات بتغطي الحالتين. اللي ماجربتهوش هو رد Groq أو Gemini الحقيقي، لأنه محتاج مفتاحك. أول ما تحط المفتاح وتشغّل `python manage.py agents` هتشوف `[llm]` وده إثبات إن الموديل هو اللي رد.
- **5 نداءات LLM لكل CV** (واحد لكل agent). لو الميزانية مهمة، `LLM_MAX_CALLS` في `.env` بيمنع أي loop، و`LLM_CACHE_DIR` بيخلي إعادة التقييم مجانية.
