# Delta Tech Solutions: Employee Handbook (fictional company)

Target: 18-22 pages, English with a short Arabic summary page per section is optional.
Source of truth: `policy_facts.json`. Every `fact` sentence must appear **word for word** in the handbook,
inside the section named in its `section` field. Add surrounding text, tables and examples around it.

| # | Section | Facts | Pages (approx.) |
|---|---|---|---|
| 1 | Welcome and Scope | (none, background only) | 1 |
| 2 | Working Hours and Attendance | F01-F03, F45 | 2 |
| 3 | Remote Work | F04-F05 | 1 |
| 4 | Leave (4.1 Annual, 4.2 Casual, 4.3 Sick, 4.4 Maternity/Paternity, 4.5 Other) | F06-F18 | 4 |
| 5 | Compensation and Bonuses | F19-F23 | 2 |
| 6 | Overtime | F24-F25 | 1 |
| 7 | Insurance and Benefits | F26-F29 | 2 |
| 8 | Probation and Performance | F30-F31 | 1 |
| 9 | Training and Development | F32-F33 | 1 |
| 10 | Expenses and Travel | F34-F35 | 1 |
| 11 | Code of Conduct | F36-F37 | 1 |
| 12 | Information Security | F38 | 1 |
| 13 | Grievances and Disciplinary Action | F39-F41 | 1-2 |
| 14 | Resignation and Termination | F42-F44 | 1 |

Rules for the writer:
1. Use numbered headings exactly as in the `section` field (the RAG chunker splits on them).
2. Do NOT mention any topic listed in `not_in_handbook.json` (stock options, sabbatical, relocation, company car, gym, childcare, degree reimbursement, adoption leave).
3. Add 2-3 tables (leave summary, bonus summary, expense limits) and one cross-reference such as "see Section 4.1".
4. Numbers are the company's own fictional policy. If you want them to match Egyptian labor law, verify against the official text first.
5. Export to PDF with real text (not images) and page numbers in the footer.
