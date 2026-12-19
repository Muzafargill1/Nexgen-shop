# POD Autopilot v2 (Printify + Etsy)

## Phone par setup (sirf ek baar)
1. **Secrets (sirf 2 zaroori):** repo > Settings > Secrets and variables > Actions > New repository secret
   - `PRINTIFY_TOKEN` (Printify > My Account > Connections > API tokens)
   - `GEMINI_API_KEY` (aistudio.google.com)
   - `PRINTIFY_SHOP_ID` ab zaroori nahi: agar aapki ek hi shop hai to system khud dhoond leta hai. Do shops hon to galti par sahi list dikha deta hai.
2. **18 files upload:** repo ke main page par Add file > Upload files > saari files select karo (`autopilot.yml` alag hai, step 3) > Commit changes. Ek hi baar mein sab upload karo.
3. **Workflow file (ek baar):** `.github/workflows/autopilot.yml` kholo > pencil icon > purana text hata kar `autopilot.yml` ka naya text paste karo > Commit. Ye file ab chhoti hai aur sab kaam `run_all.py` karta hai, isliye aage update ke liye sirf Python files upload karni hongi, workflow dobara nahi badalni.
4. Commit ke baad run **khud shuru** ho jata hai (Actions tab mein dekho). Agar na ho to Actions > autopilot > Run workflow.

Roz 11:00 PKT par bhi khud chalta hai.

## Self-healing (v5)
- Printify "8251 Variants do not match" aaye to khud: fresh catalog, phir saare variants ke saath, phir doosra provider try karta hai. Fail par DIAGNOSE line batati hai ki kaunse variant IDs galat hain.
- Gemini ki daily quota khatam ho to us run mein dobara koshish nahi (pehle 43 minute lagte the). Market research default range par chalti hai aur 1 din tak yaad rakhi jaati hai.
- Ek run mein `RUN_BUDGET_MIN` (25) minute ke baad naye products banana ruk jata hai.

## Run ke Summary page par kya dikhta hai
`run_all.py` pehle secrets check karta hai (token ki lambai aur shuruaat, aur Printify se live jaanch). Token galat ho to wajah saaf likhi aati hai. Phir har step ka ✅/❌ status Summary page par aata hai.

## Ye kya karta hai
1. Gemini 3.5 Flash-Lite se original design ideas, titles, tags, descriptions.
2. Free AI art + front / back / sleeve ka text, har print area ke size ke hisaab se.
3. `products.json` ke har enabled product par (T-shirt, Hoodie, Sweatshirt...). Blueprint/provider ID khud dhoondta hai.
4. Price engine: Printify se asli cost, Etsy fees (6.5% + 6.5% + $0.30 + $0.20), Payoneer, refund buffer aur tax kaat kar profit; price market range ke andar. Jo bik nahi sakta wo band/delete.
5. Sales report `reports/report_latest.md`: kahan problem hai (publish nahi hua, views kam, sale nahi, price zyada, order on-hold) + action plan.
6. Flop fixer: 5 din sale nahi: naya title/tags, 5 din baad price 10% kam (profit floor ke upar), 5 din baad unpublish. Jis par order aaya use nahi chhoota.
7. Pinterest pins (jab token set ho aur `PINTEREST_ENABLED=true`).

## Settings (`settings.env`, GitHub par pencil se edit)
- `NICHE`, `ITEMS_PER_RUN`, `PRODUCT_KEYS`
- `AUTO_PUBLISH=false` (draft banta hai). Mockups dekh kar `true` karo to viable products khud Etsy par live honge.
- `TAX_PCT_ON_PROFIT` accountant se poochho. Fees `ETSY_*`, `PAYONEER_PCT`.
- Flop fixer: `FLOP_STAGE_DAYS`, `FLOP_PRICE_CUT_PCT`, `FLOP_RETIRE_ACTION` (`none` = sirf report).

## Optional secrets
| Secret | Kaam |
|---|---|
| ETSY_API_KEY (+ `ETSY_SHOP_ID` settings.env mein) | Etsy views/favorites se behtar diagnosis |
| SMTP_USER, SMTP_PASS, REPORT_EMAIL_TO | report email par (`NOTIFY=true`) |
| CALLMEBOT_PHONE, CALLMEBOT_APIKEY | report WhatsApp par (sirf apne number par) |
| PINTEREST_ACCESS_TOKEN ya PINTEREST_REFRESH_TOKEN + PINTEREST_APP_ID + PINTEREST_APP_SECRET | Pinterest pins. `PINTEREST_BOARD_ID` settings.env mein. Trial access mein pins sirf aapko dikhte hain, Standard access approval chahiye. |

## Naya product jodna
`products.json` mein block copy karo: `key`, `label`, `title_has`, `colors`, `sizes`, `positions`, `market`. Blueprint/provider khali chhodo.

## Jo ho SAKTA hai aur jo NAHI
- Abandoned cart par WhatsApp/email Etsy se mumkin nahi (Etsy buyer ka contact nahi deta, rules bhi rokte hain).
- Customers ko auto-reply Etsy API se allowed nahi; `reply_helper.py` sirf draft deta hai.
- Photo badalna Printify API se bharosemand nahi: report mein salaah aati hai.
- Ye sab live Printify/Etsy/Gemini/Pinterest par abhi test nahi hua; 41 offline tests pass hain. Pehle run `AUTO_PUBLISH=false` par rakho.
- Purani `README_MOBILE*.md` aur `tests/` folder repo se delete kar sakte ho (zaroori nahi).
