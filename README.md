# POD Autopilot (Printify + Etsy)

Ye kya karta hai:
- AI se naye design ideas + slogan + Etsy title/tags/description banata hai
- Free image generator se design banata hai (ya aap khud image dalo)
- Design ko print-ready PNG banata hai, Printify par upload karke product banata hai
- Pinterest ke liye caption likh ke `products_log.csv` mein save karta hai
- Customer message ka AI draft reply deta hai (`reply_helper.py`)

Ye kya NAHI karta (aapko manually karna hoga):
- Etsy/Payoneer/Printify accounts banana
- Customer ko reply bhejna (sirf draft milta hai)
- Pinterest par post karna (caption ready milta hai)

Dhyan do: ye code maine bina internet wale environment mein likha hai, live Printify/Gemini par test nahi hua.
Pehle `ITEMS_PER_RUN=1` aur `AUTO_PUBLISH=false` ke saath chalao. Agar koi error aaye to poora error message mujhe bhej do, main fix kar dunga.

---

## Step 1: Accounts (ek baar)
1. **Payoneer** account banao (Pakistan se Etsy Payments ke liye zaroori).
2. **Etsy** par shop kholo, Payoneer se payments connect karo.
3. **Printify** account banao (free plan chalega).
4. Printify mein: My Stores > Add new store > **Etsy** > Connect. Etsy login allow karo.

## Step 2: Keys
- **Printify token:** Printify > Account/Settings > Connections (API section) > Generate token. Menu ka naam thoda alag ho sakta hai.
- **Gemini key (free):** aistudio.google.com par Google login karke "Get API key". Free tier ki rate limits hoti hain, isliye script thoda ruk ruk ke chalti hai.

## Step 3: Computer par setup
1. Python 3.10+ install karo (python.org).
2. Is folder mein terminal kholo:
   ```
   pip install -r requirements.txt
   ```
3. (Optional, background removal behtar) `pip install "rembg[cpu]"`
4. `.env.example` ki copy banao aur naam rakho `.env`, phir keys bharo.

## Step 4: Printify IDs nikalo
```
python find_catalog.py shops
python find_catalog.py blueprints "t-shirt"
python find_catalog.py providers BLUEPRINT_ID
python find_catalog.py variants BLUEPRINT_ID PROVIDER_ID
```
- `shops` se **PRINTIFY_SHOP_ID** (Etsy wali shop ka ID) lo.
- Ek t-shirt blueprint aur uska print provider chuno (quality aur shipping time Printify site par dekh lo), unke IDs `.env` mein daalo.
- `variants` se dekho ki colour/size ke naam kya hain (jaise `Black / S`) aur `COLORS`, `SIZES` usi hisaab se likho.
- `PRICE_USD` ko Printify ki cost + Etsy/Payoneer fees + profit ke hisaab se set karo. Pehle ek product ki cost dekh lo, warna loss ho sakta hai.

## Step 5: Pehla test run
1. `.env` mein: `ITEMS_PER_RUN=1`, `AUTO_PUBLISH=false`
2. `python pipeline.py`
3. Printify dashboard > Products mein draft product dekho. Mockup, design ki quality, text ki spelling check karo.
4. Theek lage to Printify se Etsy par **Publish** karo.
5. Etsy par listing kholo aur check karo:
   - **Tags** aaye ya nahi (agar nahi aaye to manually daalo)
   - **AI disclosure**: Etsy ki creativity/AI policy padho aur listing mein sahi option select karo
   - Shipping/processing settings

Design text image par chahiye to koi free font (Google Fonts se `.ttf`) download karke `FONT_PATH` mein path daalo.

AI image tools kabhi kabhi kharab ya low quality image dete hain. Agar `IMAGE_PROVIDER=pollinations` kaam na kare ya quality kharab ho to `IMAGE_PROVIDER=manual` karo: script aapko prompt print karegi, aap kisi bhi free tool se image banake `designs_inbox/<slug>.png` naam se rakho, aur script agle run mein use utha lega.

## Step 6: Orders automatic
- Printify mein Etsy store ke order settings mein **automatic order submission** on rakho (setting ka exact naam/jagah Printify ke UI mein check karo), taaki Etsy order aate hi production shuru ho.
- Printify ke paas aapka payment method (card/wallet) hona chahiye, kyunki production cost wahi se kategi.

## Step 7: Customer messages
- Etsy mein **Saved replies** aur **Auto-reply** set karo (processing time, tracking, returns).
- Jab koi message aaye: `python reply_helper.py` chalao, message paste karo, draft lo, padho, Etsy mein bhejo.
- `shop_policies.txt` mein apni asli policy likho. Draft sirf utna hi promise karega.
- Jahan draft mein `NEEDS HUMAN:` likha ho, woh aap khud handle karo (refund, gussa, legal baat).

## Step 8: Marketing (Pinterest)
- Free Pinterest business account banao.
- `products_log.csv` mein har product ka `pin_title` aur `pin_description` milega. Printify/Etsy ke mockup images ke saath pin banao, link mein Etsy listing ka URL daalo.
- Pinterest ke bulk upload ya scheduling features use kar sakte ho. Fully automatic Pinterest API ke liye alag approval lagti hai, wo baad mein dekhenge.

## Step 9: Roz automatic chalana
- **Windows:** Task Scheduler > Create Basic Task > roz ek baar `python pipeline.py` (Start in: ye folder).
- **Mac/Linux:** `crontab -e` mein `0 10 * * * cd /path/to/pod_autopilot && python pipeline.py`
- Computer ON hona chahiye. Agar nahi to GitHub Actions jaisa free scheduler ek option hai, lekin keys ko code mein kabhi mat daalo (secrets use karo). Chahiye to main uska setup bana dunga.

## Safety rules
- Pehle 1-2 hafte `AUTO_PUBLISH=false` rakho aur har design khud dekho.
- Kisi aur ka design, brand, character, celebrity ya quote use mat karo. Script prompt mein manaa karti hai, lekin final jimmedari aapki hai.
- Ek din mein bahut zyada listings mat daalo, 3-5 se shuru karo.
- Etsy aur Printify ki policies badalti rehti hain, time time par padhte raho.

## Files
- `pipeline.py` main automation
- `find_catalog.py` Printify IDs dhoondhne ke liye
- `reply_helper.py` customer reply drafts
- `shop_policies.txt` apni policies
- `products_log.csv` (run ke baad banegi) products + Pinterest captions
- `pending_ideas.json` (run ke baad banegi) adhoore ideas
