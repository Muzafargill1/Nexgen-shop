# Mobile + Cloud setup (sirf phone, sab kuch GitHub par free chalega)

GitHub Actions ek free cloud scheduler hai: aapka phone/PC band ho tab bhi script roz chalegi.
(Private repo ke liye meri jaankari ke mutabiq free plan mein mahine ke ~2000 minutes milte hain, ye kaafi hai. GitHub ke billing page par confirm kar lena.)

## A. Keys (free)

### 1. Gemini key (Google)
1. Phone browser mein **aistudio.google.com** kholo, Google account se login karo.
2. **Get API key** > **Create API key** karo, key copy karke Notes mein rakho.
3. Isme card nahi lagta. Free tier ki limits model ke hisaab se alag hoti hain (AI Studio mein "Rate limits" dekho). Agar key na bane ya region ka error aaye to mujhe batao.
4. `GEMINI_MODEL` ka naam badalta rehta hai. Agar error aaye to AI Studio mein current Flash model ka naam dekho aur `settings.env` mein daalo.

### 2. Printify token
1. Printify account banao (free) aur Etsy store connect karo (My Stores > Add store > Etsy).
2. Browser mein Printify kholo (agar menu na dikhe to browser ka **Desktop site** option on karo).
3. **My Profile > Connections** mein **Generate** dabao, token ko naam do (jaise `autopilot`), zaroori scopes chuno (shops, products, uploads, orders) aur **Generate token**.
4. Token **sirf ek baar dikhta hai**, turant copy kar lo. Ye 1 saal valid rehta hai, uske baad naya banana hoga.
5. Printify API par products banane ki ek daily limit bhi hoti hai, isliye `ITEMS_PER_RUN=3` se shuru karo.

## B. GitHub par setup
1. **github.com** par free account banao.
2. **New repository** banao, naam `pod-autopilot`, **Private** chuno.
3. Zip ko phone mein unzip karo (Files app mein zip par tap karo). Repo mein **Add file > Upload files** se in sab files ko select karke upload karo: `pipeline.py`, `common.py`, `find_catalog.py`, `reply_helper.py`, `requirements.txt`, `settings.env`, `shop_policies.txt`, `.gitignore`, README files. Commit karo.
4. Workflow file: repo mein **Add file > Create new file**, naam mein ye likho: `.github/workflows/autopilot.yml` (slash likhte hi folders ban jaate hain), `autopilot.yml` ka poora content paste karo aur commit karo.
5. Keys: **Settings > Secrets and variables > Actions > New repository secret**. Ye 3 secrets banao:
   - `PRINTIFY_TOKEN`
   - `GEMINI_API_KEY`
   - `PRINTIFY_SHOP_ID` (ye step C mein milega, abhi chhod do)

## C. Printify IDs nikalo (phone par)
1. Repo mein **Actions** tab > **autopilot** > **Run workflow**.
2. Box mein `shops` likho, Run karo. Kuch second baad us run par tap karke log kholo, wahan shop ID milegi.
3. `PRINTIFY_SHOP_ID` secret mein daalo.
4. Phir isi tarah: `blueprints t-shirt` (blueprint ID), `providers <blueprint_id>` (provider ID), `variants <blueprint_id> <provider_id>` (colour/size naam).
5. `settings.env` ko kholo (pencil icon) aur `BLUEPRINT_ID`, `PRINT_PROVIDER_ID`, `COLORS`, `SIZES`, `PRICE_USD`, `NICHE` bharo, commit karo.
   `PRICE_USD` Printify ki cost + Etsy/Payoneer fees + profit ke hisaab se rakho.

## D. Pehla test
1. `ITEMS_PER_RUN=1`, `AUTO_PUBLISH=false` rakho.
2. Actions > autopilot > Run workflow (box khali). 5-10 minute lag sakte hain.
3. Printify app/site par Products mein draft dekho: image, spelling, mockup theek hai? Tags Etsy par aaye ya nahi check karo, aur Etsy ki AI disclosure wali setting bharo.
4. Sab theek ho to Printify se Etsy par Publish karo. Kuch din manually review karte raho, phir chaho to `AUTO_PUBLISH=true` karo.
5. Run ke baad repo mein `products_log.csv` banegi: usme Pinterest ke captions milenge.

## E. Roz automatic
Workflow roz 06:00 UTC (Pakistan mein subah 11:00) chalta hai. Time badalna ho to `cron` line badlo.
GitHub kabhi kabhi bahut kam activity wale repo ke scheduled runs rok deta hai. Agar kabhi runs band dikhein to Actions tab se dobara enable karo.

## F. Image ke options
- Default: Pollinations ka free image endpoint (bina key). Anonymous use par speed limit hoti hai, isliye script har image ke beech wait karti hai. Kabhi watermark ya kharab quality aaye to image check karo.
- Apni images: kisi bhi free tool se image banao, repo ke `designs_inbox/` folder mein `<slug>.png` naam se upload karo. `pending_ideas.json` mein har idea ka slug dikhega. Script pehle inbox dekhti hai.

## G. Orders aur customer reply
- Printify mein Etsy store ki settings mein **automatic order submission** on rakho (exact jagah Printify UI mein dekho). Printify mein payment method bhi chahiye.
- Etsy app mein Saved replies aur auto-reply set karo.
- Reply draft ke liye phone par: Gemini ya Claude app kholo, `shop_policies.txt` ka text aur customer ka message paste karke likho: "Is customer ko chhota, polite reply likh do. Policy se bahar koi promise mat karna. Agar refund/gussa/legal ho to pehle 'NEEDS HUMAN' likho."

## Safety
- Pehle 1-2 hafte draft mode rakho aur har design dekho.
- Kisi aur ka design, brand, character, celebrity ya quote mat use karo.
- Keys kabhi repo ki files mein mat likhna, sirf Secrets mein.
