# POD Autopilot v2 (Printify + Etsy, Pakistan payout via Payoneer)

## Ye kya karta hai (roz 11:00 PKT par, GitHub Actions se, free)
1. **Idea + listing text:** Gemini (3.5 Flash-Lite) niche ke hisaab se original slogan, title, 13 tags, description banata hai.
2. **Design:** free AI art + front / back / sleeve ka text. Har print area ka size Printify se khud padhta hai.
3. **Product types:** `products.json` ke har enabled product par (T-shirt, Hoodie, Sweatshirt...). Blueprint/provider ID khud dhoondta hai.
4. **Price engine:** Printify se asli cost padhta hai, phir Etsy fees (6.5% + 6.5% + $0.30 + $0.20), Payoneer, refund buffer aur tax kaat kar profit nikalta hai. Price market ke typical price ke aas-paas rakhta hai aur market ki upar hadd se kabhi zyada nahi. Jo size/product profit ke saath nahi bik sakta wo band ya delete ho jata hai.
5. **Sales report:** `reports/report_latest.md` mein har product ki problem: publish nahi hua, views kam, views par sale nahi, price zyada, order on-hold. Saath mein Hinglish action plan.

6. **Flop fixer (`flops.py`):** Etsy par live product par 5 din mein ek bhi sale nahi: pehle naya title + tags (Etsy par re-publish), 5 din baad price 10% kam (profit floor se neeche kabhi nahi), 5 din baad listing unpublish. Jis product par ek order aa gaya use ye chhoota nahi. Printify data na mile to kuch nahi chhedta. Har action `flop_log.csv` aur report mein aata hai. Photo badalna Printify API se bharosemand nahi, isliye report mein "photo badlo" ki salaah aati hai; Printify mein naya mockup default karke "Publish" dabana padega.
7. **Pinterest (`pinterest.py`):** live Etsy products ke mockup + Etsy link ke saath roz `PINS_PER_RUN` pins; har product max 3 baar, 14 din ke gap se, naye angle ke text ke saath.

## Setup (ek baar)
GitHub repo > Settings > Secrets and variables > Actions > New repository secret:

| Secret | Zaroori? | Kahan se |
|---|---|---|
| PRINTIFY_TOKEN | haan | Printify > Account > Connections > API token |
| PRINTIFY_SHOP_ID | haan | Actions mein `find_catalog.py shops` chalao (catalog_args = `shops`) |
| GEMINI_API_KEY | haan | aistudio.google.com |
| ETSY_API_KEY | optional | developers.etsy.com par app banao; jo `x-api-key` format wahan dikhe wahi paste karo |
| SMTP_USER, SMTP_PASS, REPORT_EMAIL_TO | optional | Gmail address + Gmail "App Password" |
| CALLMEBOT_PHONE, CALLMEBOT_APIKEY | optional | callmebot.com se free WhatsApp key (sirf apne number par alert) |
| PINTEREST_ACCESS_TOKEN (ya PINTEREST_REFRESH_TOKEN + PINTEREST_APP_ID + PINTEREST_APP_SECRET) | Pinterest ke liye | developers.pinterest.com par app banao. Refresh token wala tareeqa behtar hai, kyunki access token jaldi expire hota hai |

**Pinterest dhyan:** shuru mein "Trial access" milti hai, jismein pins sirf aapko dikhte hain. Sabko dikhne ke liye Pinterest se "Standard access" ki approval leni padti hai. Phir `settings.env` mein `PINTEREST_BOARD_ID` aur `PINTEREST_ENABLED=true` karo.

Phir `settings.env` mein `NICHE`, `TAX_PCT_ON_PROFIT` (accountant se poochho) aur chahiye to `ETSY_SHOP_ID`, `NOTIFY=true` set karo.

## Files badalne ka tareeqa
Is folder ki saari files repo mein replace karo. `autopilot.yml` ko `.github/workflows/` mein rakhna hai. Purani `README_MOBILE*.md` delete kar do.

## Naya product (jaise mug, cap) jodna
`products.json` mein ek block copy karo: `key`, `label`, `title_has` (naam ke words), `colors`, `sizes`, `positions`, `market` (aam Etsy price) bharo. Blueprint/provider khali chhodo. Phir `settings.env` mein `PRODUCT_KEYS` khali rakho. Dhyan: mug/cap jaise products ke positions alag hote hain; jo position product mein nahi hota wo khud hat jata hai.

## Pehla run kaise karein
1. Actions > autopilot > Run workflow > `catalog_args` mein `blueprints hoodie` (check) ya khali chhodo.
2. `AUTO_PUBLISH=false` se shuru karo. Printify mein drafts dekho, mockups theek lagein to `true` karo.

## Jo ho SAKTA hai aur jo NAHI
- **Abandoned cart par WhatsApp/email: Etsy se mumkin nahi.** Etsy sellers ko cart-chhodne waalon ka naam/email/number nahi deta, aur Etsy ke rules buyers ko Etsy ke bahar contact karne se rokte hain. Etsy ke andar "targeted offers" jaisa built-in feature dhoondo (Shop Manager > Marketing). Ye cheez sirf apni khud ki website (Shopify/WooCommerce) par mumkin hai.
- **Customer se baat:** `reply_helper.py` draft banata hai, bhejna aap karte ho (Etsy API se auto reply allowed nahi).
- Sales stats ke liye Etsy API key chahiye. Bina key ke bhi Printify ke orders aur publish status ka report banta hai.
- Print area jitne zyada, Printify cost utni zyada. Engine pehle sab areas try karta hai, mehnga ho to sirf front par aa jata hai.
- Ye sab **live Printify/Etsy/Gemini par abhi test nahi hua**. 34 offline tests pass hain (fake Printify ke saath). Pehla run `AUTO_PUBLISH=false` par karo.
