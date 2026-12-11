# QA Testing Agent: Explainer Script

Yeh script aap kisi ko bhi project samjhane ke liye bol ya padh sakte hain
(teacher, dost, manager, interview). Har hissa 1 se 2 minute ka hai.
Jo cheezein abhi nahi bani, woh saaf likhi hain, taake aap kisi ke saamne jhoot na bolein.

---

## 1. Project kya hai? (30 second)

> "Meri project ek **AI QA Testing Agent** hai.
> Aap usay ek website ya API ka address dete hain. Woh khud test plan banata hai,
> tests chalata hai, aur end mein **ek report** deta hai.
> Report ki pehli line manager ke liye hoti hai: **Ready hai, ya nahi.**
> Uske neeche developer ke liye tafseel hoti hai: kya toota, kaise dohrayein,
> aur saboot (evidence) kya hai."

**Ek line mein:** *Request do, plan banao, approve karo, tests chalao, report lo.*

**Asal usool (yeh zaroor bolein):**
> "AI sirf **likhta aur sochta** hai. Asal **faislay code karta hai**: kaunsi site
> chhoo sakte hain, kitne test pass hue, verdict kya hai. Isliye AI jhoot nahi bol sakta."

---

## 2. Kitne agents hain? (1 minute)

Project mein **8 kirdaar (roles)** hain. Socho ke ek chhoti QA team hai:

| # | Agent | Kaam | Haal |
|---|---|---|---|
| 1 | **Planner** | Request padh kar test plan banata hai, sab se khatarnak cheez pehle | Kaam karta hai |
| 2 | **API Tester** | Plan ke mutabiq API tests likhta aur chalata hai | Kaam karta hai |
| 3 | **Functional Tester** | **Asli browser (Chromium)** mein website chalata hai: page kholta hai, click karta hai, form bharta hai, text dekhta hai | Kaam karta hai |
| 4 | **Security Tester** | Mehfooz (sirf padhne wale) checks: HTTPS, security headers, cookie flags, public `.env`/`.git`, error mein andar ki maloomat | Kaam karta hai |
| 5 | **Performance Tester** | Page ya API ko kuch baar chala kar jawab ka waqt napta hai aur limit se milata hai | Kaam karta hai |
| 6 | **Analyst** | Fail hue tests ko findings (masail) mein jodta hai | Kaam karta hai |
| 7 | **Writer** | Saaf, aasan zubaan mein report likhta hai | Kaam karta hai |
| 8 | **Reviewer** | Report check karta hai: bina saboot koi daawa to nahi? mushkil lafz to nahi? | Kaam karta hai |

Inke ilawa do aam (bina AI) hissay hain: **Approval Gate** (insaan "haan/na" kehta hai) aur
**Collect/Finalise** (nateeje jama karna aur report save karna).

> **Sach batayein:** **saaray 8 kirdaar kaam karte hain**. Lekin teeno naye tester abhi *pehla version* hain
> (neeche section 5 mein hadd likhi hai).

---

## 3. Kisi website ki testing kaise hoti hai? (2 minute)

Maan lo hum `https://shop.example.com` test karna chahte hain.

**Qadam 1: Target register karo.**
Admin website ko "allowlist" mein daalta hai. Jo site allowlist mein nahi, system usay
**chhoota hi nahi**. Yeh pehli hifazat hai.

**Qadam 2: Run shuru karo.**
QA lead batata hai: kya test karna hai (abhi API), aur budget kitna (kitne tokens, kitni calls).

**Qadam 2.5: Recon: pehle site dekhna.**
Plan se pehle agent site ka home page aur kuch links parhta hai (sirf padhne wali requests): kaun se pages, forms aur buttons asal mein hain. Isse planner mann-ghadat pages ke tests nahi likhta.

**Qadam 3: Planner plan banata hai.**
AI test cases likhta hai: jaise "login ke baghair admin page nahi khulna chahiye" (sab se zyada khatarnak),
phir "items ki list aani chahiye" (kam khatarnak). Code check karta hai ke plan scope ke andar hai.

**Qadam 4: Insaan approve karta hai.**
Run ruk jata hai. Aap plan dekhte hain. Approve karo to aage badhta hai, reject karo to dobara plan
banta hai (zyada se zyada 3 baar).

**Qadam 5: Chaar tester ek saath tests chalate hain.**
Har tester ke liye AI sirf ek chhota check likhta hai, phir **code** use chalata hai aur pass/fail tay karta hai.
AI khud kuch nahi bhejta.
- **API:** `GET /api/admin`, ummeed `401`.
- **Functional:** asli browser mein "Search box mein 'shoes' likho, Go dabao, 'Results' dikhna chahiye".
- **Security:** "security headers aur cookie flags dekho", code khud check karta hai.
- **Performance:** home page 5 baar chalao, sab se sust jawab 2 second se kam hona chahiye.

**Qadam 6: Analyst masail banata hai.**
Jo tests fail hue, unhein findings mein jodta hai. Severity (critical/high/medium/low) aur saboot
**code** lagata hai.

**Qadam 7: Writer likhta hai, Reviewer parakhta hai.**
Report likhi jati hai, reviewer ghalti pakadta hai, aur zarurat ho to dobara likhi jati hai
(zyada se zyada 3 round).

**Qadam 8: Report tayyar.**
Pehle verdict (Ready / Almost ready / Not ready), phir scoreboard, kya theek chal raha hai,
agle qadam, aur neeche developer ki tafseel. HTML mein download ho sakti hai.

### Ek zaroori sach

> "Planner ab plan se pehle site dekhta hai (recon), to asli pages ke tests likhta hai. Phir bhi jahan andaza lagana pare,
> woh test '(assumed)' likha hota hai, aur andaze par fail hua test kabhi 'Verified' finding nahi banta.
> JavaScript se bani badi sites aur login ke peeche ke pages abhi nahi dekh pata."

---

## 4. System khud ko kaise check karta hai? (2 minute)

Yeh project ka sab se mazboot hissa hai. Teen satehon par hifazat hai.

### A) Hifazat: har call ek darwaze se guzarti hai (Safety Wrapper)
Agent ko kabhi seedha tool nahi milta. Har call is tarteeb se check hoti hai:

1. Run abhi chal raha hai aur budget bacha hai?
2. Website allowlist mein hai? (chalaki wale addresses jaise `good.com@evil.com` bhi rok diye jate hain)
3. Kaam nuqsaan wala to nahi? (DELETE aur bulk delete **block**)
4. Aik host par bohat tez calls to nahi?
5. Password/token vault se lagta hai, **agent ko kabhi dikhta nahi**
6. Time-out aur chhote retry
7. Zaati maloomat chhupa di jati hai (redaction)
8. Jawab **hash ke saath saboot** ban kar save hota hai (badla na ja sake)
9. Har qadam audit log mein likha jata hai

### B) Sachai: facts code nikalta hai, AI nahi
- Verdict, pass/fail ginti, coverage, severity, evidence: sab **code** hisaab se nikalta hai.
- "Verified" finding ke liye saboot zaroori hai. Shaky (kabhi pass, kabhi fail) test kabhi "Verified" nahi hota.
- Jo hissa test nahi hua, report mein **"not tested" aur wajah** likhi hoti hai. Jhooti tasalli nahi.

### C) Report ka muaina (Reviewer)
Pehle **code ke rules**: verdict likha hai? saboot ke bagair "Verified" to nahi? mushkil lafz
(jaise "endpoint") glossary mein samjhaye? jumla 25 lafz se chhota? Phir **AI reviewer** baqi
nazuk masail dekhta hai. Fail ho to wapas writer ke paas (max 3 baar).

### D) Project ka apna test
- **210 automatic tests** pass hote hain (asli Chromium ke 6 tests bhi), aur har safety rule ka alag test hai.
- Ruff (code ki safai) clean hai.
- **Crash resume:** run beech mein toot jaye to restart par wahin se dobara chalta hai, kaam dohrata nahi.
- **Live test:** asli Groq AI + asli browser ke saath chaaron testers ek local demo website par chale (jis mein jaan boojh kar kamzoriyan thin). Security tester ne public `.env` file, unsafe cookie aur missing security headers pakde, aur report mein critical finding bani.

---

## 5. Abhi kya kaam karta hai, aur kya baqi hai (30 second)

**Kaam karta hai:** safety, planning, **chaaron tester (API, browser, security, performance)**, analysis, report, review,
database, crash resume, Groq (free) aur Claude ka adapter (Claude abhi live test nahi hua).

**Hadd (pehla version):** browser tester login nahi kar sakta aur screenshot nahi leta; security sirf passive checks hain
(koi scanner ya hamla nahi); performance sirf latency probe hai, load test nahi (load se site gir sakti hai).

**Baqi hai:** React UI, plan se pehle site dekhna (recon), PDF/Word export, asli (bahari) website par test.

---

## 6. Sawal jawab ke liye tayyar jawab

**"Kya AI jhoot bol sakta hai?"**
Report ke facts code nikalta hai, AI sirf alfaaz likhta hai. Aur reviewer bina saboot ka daawa pakadta hai.

**"Kya yeh meri website ko nuqsaan pahuncha sakta hai?"**
Nahi. Sirf allowlisted site chhoo sakta hai, DELETE aur bulk kaam block hain, aur budget khatam hote hi ruk jata hai.

**"Free model se kaam chalega?"**
Haan, Groq se poora run chala. Lekin free model kabhi galat format deta hai, to retry lagte hain.
Baad mein sirf `.env` mein Claude ki key daal ke badla ja sakta hai, code nahi badalna.

**"Abhi kitna kaamil hai?"**
Design aur safety mazboot hain. Asli testing ki coverage abhi kam hai (sirf API). Isliye roadmap mein
baqi tester aur OpenAPI planning hain.

---

## Yaad rakhne wali 5 baatein

1. Request do, plan banao, approve karo, tests chalao, report lo.
2. AI likhta hai, **code faisla karta hai**.
3. 8 roles hain aur **saare kaam karte hain** (teeno naye tester pehla version hain).
4. Har call **safety wrapper** se guzarti hai, allowlist ke bahar kuch nahi.
5. Jo test nahi hua, report mein saaf likha hota hai.
