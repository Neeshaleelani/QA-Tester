# Demo Guide: Sir ko QA Agent dikhane ke liye

Yeh guide aap ke liye hai jab aap project ko live dikhana chahte hain, aur PC pehle se load mein hai.
Sab kuch tajurbe se likha hai: ek asli site par poora run kiya gaya (140 second, 10 tests).

---

## 1. Ek baar ki tayyari (demo se pehle, ghar par)

```bash
cd backend
uv sync                                   # saari libraries
uv run playwright install chromium        # browser, ek baar (lagbhag 150 MB)
```

`backend/.env` mein yeh do cheezein hon (key kisi ko na dikhayein):

```
QA_API_TOKENS={"koi-lamba-token":{"name":"you","role":"admin"}}
QA_GROQ_API_KEY=gsk_...
```

**Demo se pehle ek baar zaroor chala kar dekhein**, taake internet, key aur browser sab theek hon:

```bash
uv run python -m scripts.test_site https://the-internet.herokuapp.com --yes --no-open
```

---

## 2. PC halka rakhne ke tareeqe

| Kya karein | Kyun |
|---|---|
| Baqi heavy apps band karein (Chrome ke bohat tabs, games, Docker) | Sab se zyada RAM wahi khate hain |
| `uvicorn --reload` **na** chalayein | Reload har file par nazar rakhta hai, CPU khata hai |
| Seedha `scripts.test_site` chalayein | Alag server aur UI ki zaroorat nahi, sirf ek process |
| RAM bohat kam ho to `--no-browser` lagayein | Chromium (~200-400 MB) skip, baqi teeno tester chalte hain |
| Sirf kuch tester chahiye to `--scope security performance` | Kam tests, kam waqt |

Agent khud bhi halka chalta hai: ek hi Chromium baar baar istemal hota hai (45 second idle rehne par band),
images/fonts/video download nahi hote, ek waqt mein ek hi browser test, ek run mein zyada se zyada 15 tests,
aur site par har 0.4 second mein sirf ek request.

---

## 3. Demo kaise karein (5 minute ki script)

**Qadam 1: Batayein ye kya hai (30 second).**
> "Yeh ek AI QA team hai. Aap website ka address dete hain, woh khud site dekhta hai, test plan banata hai,
> tests chalata hai, aur ek report deta hai: pehle manager ke liye 'ready hai ya nahi', phir developer ke liye tafseel."

README ka Mermaid diagram (GitHub par) dikhayein: https://github.com/Neeshaleelani/QA-Tester

**Qadam 2: Live run, approval ke saath (2 se 3 minute).**

```bash
cd backend
uv run python -m scripts.test_site https://the-internet.herokuapp.com --approve
```

Screen par yeh hoga, aur aap bolte jayein:
1. `looking at the site and writing a test plan`: "Pehle agent site dekhta hai (recon), phir plan banata hai."
2. **Plan nazar aata hai** aur poochta hai `Approve this plan?`: "Yeh **approval gate** hai. Insaan ki ijazat ke bina tests shuru nahi hote." `yes` likhein.
3. `running the tests`: "Chaar tester ek saath: API, asli browser, security, performance."
4. `writing the report`, `checking the report`: "Writer likhta hai, reviewer ghalti pakadta hai."
5. Verdict, test list aur findings print hote hain, aur **report browser mein khul jati hai**.

**Qadam 3: Report dikhayein.**
Pehle verdict (ek line), phir scoreboard, phir findings. Ek finding kholein: kya toota, kaise dohrayein, saboot (evidence).
> "Dekhiye pehle manager ki zubaan, neeche developer ki tafseel. Aur jo test nahi ho saka woh 'not tested' likha hota hai, jhoot nahi."

**Qadam 4: Bharosa kaise banta hai (1 minute).**
```bash
uv run pytest -q          # 222 tests, lagbhag 30 second
```
> "Facts (ginti, verdict, severity, saboot) **code** nikalta hai, AI nahi. AI sirf alfaaz likhta hai.
> Har safety rule ka alag test hai."

---

## 4. Kaun si site test karein

| Site | Kyun theek hai |
|---|---|
| Apni khud ki site ya `http://127.0.0.1:port` | Aap ki apni cheez |
| `https://the-internet.herokuapp.com` | Test practice ke liye hi bani hai, asli HTML, behtareen demo |
| `https://books.toscrape.com` | Scraping/testing practice site |
| `https://www.saucedemo.com` | Practice site, lekin JavaScript se bani hai, to recon kam dekh pata hai |

**Kisi aur ki site par ijazat ke baghair mat chalayein.** Command khud poochta hai ke site aap ki hai ya ijazat hai
(`--yes` se yeh sawal skip hota hai, sirf apni ya practice sites par lagayein).

---

## 5. Agar kuch na chale (plan B)

| Masla | Hal |
|---|---|
| Internet ya Groq nahi chal raha / rate limit | Offline demo: `uv run python -m scripts.demo_report` (scripted model, nakli dukaan), phir `out/sample_report.html` kholein |
| `Chromium is not installed` | `uv run playwright install chromium` ya `--no-browser` |
| `No model key found` | `backend/.env` mein `QA_GROQ_API_KEY=...` daalein |
| Report ke neeche "did not pass every review check" | Aam hai: free model kabhi lafz theek se samjha nahi pata. Report phir bhi bani, aur masla saaf likha hota hai |
| Free model ne format galat diya | Khud dobara koshish karta hai (2 baar), phir saaf error likhta hai |

---

## 6. Sach: jo sawal sir pooch sakte hain

**"Kya yeh meri site ko nuqsaan pahuncha sakta hai?"**
Nahi. Sirf wahi site chhoo sakta hai jo aap ne di, sirf padhne wali requests (GET) bhejta hai, DELETE aur Delete/Pay/Buy button blocked hain, aur budget khatam hote hi ruk jata hai.

**"Kya AI jhoot bol sakta hai?"**
Report ke facts code nikalta hai. Jo test AI ke andaze (assumed) par tha aur fail hua, woh kabhi "Verified" nahi banta, sirf "Suspected".

**"Kya yeh kisi bhi site par kaam karta hai?"**
Chhoti, aam HTML sites par achha. JavaScript se bani badi apps (React) par recon kam dekhta hai to tests kam aur broad hote hain. Login ke peeche ke pages abhi nahi dekhta.

**"Performance test ke numbers kitne sahi hain?"**
Yeh load test nahi, halka latency probe hai (3 se 10 requests). Har request nayi connection kholti hai, to door ki site par numbers asal se thode zyada aate hain, kam nahi.

**"Abhi kya baqi hai?"**
React UI, login ke baad ke pages, screenshots, PDF export, aur Claude adapter ka live test.

---

## 7. Yaad rakhne wali 5 baatein

1. Command: `uv run python -m scripts.test_site <site> --approve`
2. Pehle site dekhta hai (recon), phir plan, phir **aap approve karte hain**.
3. Chaar tester: API, asli browser, security, performance.
4. AI likhta hai, **code faisla karta hai**.
5. Jo test nahi hua woh saaf likha hota hai, aur andaze se fail hua test kabhi "Verified" nahi banta.
