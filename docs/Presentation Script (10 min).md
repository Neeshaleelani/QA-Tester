# 10-Minute Presentation Script: QA Testing Agent

Language: Roman Urdu + simple English. Audience: non-technical log aur beginner developers.
Order: **High level (kya aur kyun) → Middle (flow, agents) → Low level (tools, database) → Report.**
Har section ke saath time likha hai. Total: about 10 minutes (~1400 words).

Tip: har section mein pehle **"Bolna hai"** parho, phir **"Dikhana hai"** (slide ya diagram jo docs mein hai).

---

## 1. Opening: problem aur idea (0:00 – 1:00)

**Bolna hai:**

"Assalam o Alaikum. Aaj main aap ko ek project dikhane wala hoon: **QA Testing Agent**.

Pehle ek sawal. Jab ek company website banati hai, to release se pehle koi na koi usay **test** karta hai: button chal raha hai? login theek hai? site slow to nahi? koi security hole to nahi? Is kaam ko **QA** (Quality Assurance) kehte hain. Yeh kaam slow hai aur mehnat wala hai.

Hamara idea simple hai: **ek AI ki chhoti si QA team**, jo website ko test kare, aur aakhir mein **sirf ek report** de. Us report ko do log parh sakte hain:

- **Manager**: usay sirf jawab chahiye, *'Ready to ship? Haan, abhi nahi, ya bilkul nahi.'*
- **Developer**: usay detail chahiye, *'kahan toota, kaise dobara karun, wajah kya hai.'*"

**Dikhana hai:** README ka pehla paragraph.

---

## 2. Golden rule (1:00 – 1:45)

**Bolna hai:**

"Is project ka sab se zaroori usool yeh hai:

> **AI proposes, code decides.** (AI sujhata hai, code faisla karta hai.)

Matlab AI sirf **alfaaz** likhta hai aur **plan** banata hai. Lekin **facts**, yani kaunsi site touch hogi, kitne test pass hue, verdict kya hai, saboot kya hai, yeh sab **normal Python code** tay karta hai.

Kyun? Kyunke AI kabhi kabhi jhoot bol deta hai (isay *hallucination* kehte hain). Is design se AI na koi jhoota 'pass' likh sakta hai, na safety check skip kar sakta hai, aur na bina saboot ke koi bug claim kar sakta hai."

**Dikhana hai:** High Level Design, section 1 (design goals).

---

## 3. Poora flow, high level (1:45 – 3:30)

**Bolna hai:**

"Ab flow dekhte hain. Isay ek **team** samjhein, jis mein har member ka ek kaam hai:

1. **Recon**: pehle site ko dekhta hai: home page, kuch links, forms, buttons. Yeh AI nahi, **plain code** hai, sirf parhta hai.
2. **Planner** (AI): Recon ki information se **test plan** likhta hai, sab se risky cheezein pehle, zyada se zyada 15 tests.
3. **Approval** (insaan): aap plan dekhte hain aur **Approve** ya **Reject** karte hain. Reject karein to planner feedback ke saath dobara plan banata hai (maximum 3 baar).
4. **Testers** (aik saath, parallel):
   - **API tester**: requests bhejta hai aur jawab check karta hai.
   - **Functional tester**: **asli browser** mein site use karta hai: click, type, text dekhna.
   - **Security tester**: safe, read-only checks.
   - **Performance tester**: page kitni der mein khulta hai.
   - **Code tester**: GitHub repo ka source code scan karta hai (optional).
5. **Analyst** (AI + code): jo fail hua usay findings mein group karta hai. Severity aur saboot **code** lagata hai.
6. **Writer** (AI): aasaan alfaaz mein report likhta hai.
7. **Reviewer**: check karta hai ke koi daawa bina saboot ke to nahi, ya mushkil lafz to nahi. Ghalti ho to Writer ko wapas bhejta hai, maximum 3 baar.
8. **Finalise**: report save.

Ek line mein: **request → site dekho → plan → approval → tests → findings → report → review → done.**

Is poore flow ko **LangGraph** chalata hai. LangGraph ek Python **library** hai jo AI agents ko ek graph ki tarah jorti hai: kaun sa step pehle, kaun sa baad mein, kaun sa saath saath. Agar server beech mein crash ho jaye, to LangGraph ka **checkpoint** hamein wahin se dobara shuru karne deta hai."

**Dikhana hai:** High Level Design, section 4 (agent graph diagram) ya README ka pehla flowchart.

---

## 4. Safety: asli site par kyun mehfooz hai (3:30 – 4:30)

**Bolna hai:**

"Ek bara sawal: agar AI asli website par chale to kuch bigaar de to? Is liye agents ko **kabhi seedha tool nahi milta**. Har call ek **Safety Wrapper** se guzarti hai, jaise airport ki security. Woh in cheezon ko check karta hai:

- Kya run abhi active hai? Budget bacha hai? (tokens aur tool calls ki **hard limit**.)
- Kya yeh website **allowlist** mein hai? Sirf wahi hosts, jinhein hum ne ijazat di.
- Kya action khatarnak hai? **DELETE**, bulk delete, ya browser mein *Delete / Pay / Buy / Checkout* button, sab **blocked**.
- Rate limit: site par bohat tez requests nahi.
- Password ya secret AI ko nahi dikhta, wrapper khud lagata hai.
- Personal data **redact** (chhupa) kar ke save hota hai.
- Har jawab **evidence** ban kar save hota hai, ek **SHA-256 hash** ke saath, taake baad mein koi usay chupke se badal na sake.

Aur **production** site to environment list mein hai hi nahi. Sirf dev, staging, test."

**Dikhana hai:** Low Level Design, section 5 (safety pipeline).

---

## 5. Technology: kaunsi cheez kya hai (4:30 – 6:30)

**Bolna hai:**

"Ab beginners ke liye: humne kaunsi technology use ki aur **kyun**.

**Backend (dimaagh):**
- **Python 3.12**: main language.
- **FastAPI**: yeh woh **web server** hai jo API deta hai, jaise 'run shuru karo', 'plan approve karo', 'report do'. Tez hai aur khud documentation banata hai `/docs` par.
- **LangGraph**: agents ka flow chalata hai (upar bataya).
- **Pydantic**: har AI jawab ko ek **fixed shape** se match karta hai. Agar AI ne ghalat format diya to wahin reject. Isay samjhein jaise form jisme har khana bharna zaroori hai.
- **uv**: Python packages manage karne ka tool. `pyproject.toml` se sab khud install.

**AI model:**
- **Groq** (free) ya **Claude**. Sirf ek **setting** (`QA_LLM_PROVIDER`) se badal jate hain, code nahi badalna parta. Bare kaam (plan, analysis, report) ke liye *strong* model, tester ke liye *fast* model.

**Browser wala agent: Playwright**
- **Playwright** ek **library** hai jo ek **asli Chromium browser** ko code se control karti hai: page kholo, button par click, text likho, check karo ke kya dikha. Matlab ek robot jo insaan ki tarah site chalata hai.
- Hum ek hi browser share karte hain aur aik waqt mein ek test chalate hain, taake laptop slow na ho. 45 second khali rahe to browser band.
- AI sirf chhote **steps** likhta hai: `click`, `fill`, `expect_text`. Free scripting nahi, is liye safe.

**API / Security / Performance: httpx**
- **httpx** ek Python library hai jo HTTP requests bhejti hai. Isay hum redirects follow nahi karne dete, taake request allowlist se bahar na ja sake.
- Security tester sirf 8 **passive** checks karta hai: HTTPS, security headers, cookies, exposed `.env` ya `.git` files, error leaks. Koi attack nahi.
- Performance tester 3 se 10 requests bhej kar median aur p95 time naapta hai. Yeh load test nahi, site gir nahi sakti.

**Code scan:**
- GitHub ki **public** repo ki **shallow, read-only copy** (`git clone --depth 1`), Python ke `ast` module se parhna, aur copy delete. Code **kabhi run nahi hota**. 8 checks: secrets, `eval`/shell calls, SQL injection, weak hash, bina login ke write endpoints, wagera.

**Frontend (chehra): React + Vite**
- **React** UI banane ki library hai; **Vite** usay build karta hai. FastAPI wohi build serve karta hai, yani **ek hi command**, ek hi process."

**Dikhana hai:** Technical Requirements, section 4 (stack table).

---

## 6. Database aur storage (6:30 – 7:30)

**Bolna hai:**

"Data kahan save hota hai?

- **SQLite**: ek simple file wali database (`backend/data/qa_agent.db`). **SQLAlchemy** library se use hoti hai. Production mein isay **PostgreSQL** se badalna sirf connection string ka kaam hai.
- **7 tables**:
  - `targets`: kaunsi site, allowlisted hai ya nahi.
  - `runs`: har test run, status, budget, verdict.
  - `test_plans`: planner ka plan (har reject par naya version).
  - `evidence`: saboot ka index, uri aur SHA-256.
  - `findings`: masle, severity aur confidence ke saath.
  - `reports`: report ke versions.
  - `agent_events`: har agent ne kya kiya, poora **audit trail**.
- **Evidence aur agent_events append-only** hain: database trigger kisi bhi UPDATE ko rok deta hai. Saboot badla nahi ja sakta.
- **Checkpoints**: alag SQLite file mein LangGraph ki state. Crash ke baad run wahin se resume hota hai.
- **Object store**: evidence files aur HTML reports disk par, hash ke saath."

**Dikhana hai:** Backend Schema, ER diagram (section 2).

---

## 7. Report: sab se zaroori hissa (7:30 – 9:15)

**Bolna hai:**

"Ab aakhri aur sab se important cheez: **report**. Yeh **do layers** mein hai.

**Upar wali layer: Manager ke liye (non-tech)**
1. **Verdict banner**: teen mein se ek:
   - ✅ **Ready to ship**: koi serious masla nahi.
   - 🟡 **Almost ready**: chhote masle, jald theek karein.
   - ⛔ **Not ready**: serious masla mila.
2. **Scoreboard**: Critical, High, Medium, Low ginti, aur kitne tests pass, fail, ya not run.
3. **Next steps**: *Fix now*, *Fix before release*, *Fix later*, har ek ke saath effort (small, medium, large).
4. **What works well**: kya theek chal raha hai.
5. **Coverage**: kaunse areas **tested**, **partly**, ya **not tested**, aur wajah ke saath. Report kabhi nahi chupati ke kya test nahi hua.
6. **Glossary**: mushkil lafz ka aasaan matlab.

**Neeche wali layer: Developer ke liye (beginner tech)**
Har finding mein:
- **What goes wrong** aur **Why it matters** (simple alfaaz mein),
- **How to see it**: reproduce karne ke steps,
- Expected aur actual result,
- **For developers**: likely cause, suggested fix, kaise verify karein,
- **Evidence** button: asli request/response, hash verified.
- Aur ek **Verified** ya **Suspected** tag.

**Verified vs Suspected** ko aasaan samjhein: *Verified* matlab saboot ke saath pakka masla. *Suspected* matlab shak hai, jaise AI ne ek page guess kiya jo shayad hai hi nahi, ya code ka pattern-based guess. Bina saboot ke koi finding Verified ban hi nahi sakti, Pydantic rule rok deta hai.

**Verdict kaise nikalta hai?** AI se nahi, ek seedhe **rule** se:
- Koi Critical, ya koi **Verified High** → **Not ready**.
- Koi aur masla, ya koi test chala hi nahi → **Almost ready**.
- Kuch nahi → **Ready**.

**Report ka formate:** screen par React UI mein (verdict, tabs: Findings, Next steps, All tests, Coverage, Glossary), aur **HTML file download** bhi hoti hai jo kisi ko bhi email ho sakti hai. PDF aur Word agla step hai.

Aur **Reviewer** pehle check kar leta hai ke report mein jargon na ho, har daawe ke peeche saboot ho, aur gap ki wajah likhi ho."

**Dikhana hai:** UI UX Brief, section 5 (report design) ya ek asli report live.

---

## 8. Honest limits aur closing (9:15 – 10:00)

**Bolna hai:**

"Imaandari se batata hoon ke abhi kya **nahi** hai:
- Browser tester abhi **login** nahi kar sakta.
- Security sirf passive checks hain, scanner nahi.
- Performance sirf probe hai, load test nahi.
- Database SQLite hai, PostgreSQL agla step.
- Do runs ka **compare**, ek finding ka **re-run**, aur PDF/Word export **Release 2** mein.

Jo kuch test nahi ho sakta, report likhti hai **'not tested'** aur wajah. Woh pass hone ka dikhawa nahi karti.

**Ek jumla mein:** yeh ek AI QA team hai jo site dekhti hai, plan banati hai, aap ki ijazat se test karti hai, aur manager aur developer dono ke liye ek **saaf, saboot wali report** deti hai, aur safety ke saath, kyunke *AI sujhata hai, code faisla karta hai.*

Shukriya. Koi sawal?"

---

## Bonus: mumkin sawal aur jawab

| Sawal | Jawab (short) |
| --- | --- |
| Agar AI ghalat bug likh de? | Evidence ke bina Verified nahi; Reviewer check karta hai; guess wale tests Suspected rehte hain. |
| Production site par chala den? | Nahi; production environment hai hi nahi, aur sirf allowlist wali site chalti hai. |
| Kitna kharch hoga? | Har run par token aur tool-call ki hard limit; Groq free tier chalta hai. |
| Kitna time lagta hai? | Chhoti site par lagbhag 1 se 2.5 minute. |
| Crash ho jaye to? | Checkpoint se run wahin se resume. |
| Naya tester add karna? | Ek node file, ek check schema, ek prompt; baqi system nahi badalta. |

## Time summary

| Section | Time |
| --- | --- |
| 1. Problem aur idea | 1:00 |
| 2. Golden rule | 0:45 |
| 3. Flow | 1:45 |
| 4. Safety | 1:00 |
| 5. Technology (Playwright, FastAPI, LangGraph...) | 2:00 |
| 6. Database | 1:00 |
| 7. Report | 1:45 |
| 8. Limits aur closing | 0:45 |
| **Total** | **~10:00** |
