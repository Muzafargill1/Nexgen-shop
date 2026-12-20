"""Sales diagnosis + stuck order monitor."""
import csv
import json
from datetime import date, datetime, timezone

import common
from common import ROOT, env, env_bool, env_int
from notify import notify

LOG = ROOT / "products_log.csv"
REPORTS = ROOT / "reports"
BAD_ORDER = ("on-hold", "canceled", "cancelled", "payment-not-received", "has-issues")


def _pages(path, key="data", max_pages=6):
    items, page = [], 1
    while page <= max_pages:
        data = common.printify("GET", path, params={"limit": 50, "page": page})
        items += data.get(key, []) if isinstance(data, dict) else []
        if not isinstance(data, dict) or page >= int(data.get("last_page", 1)):
            break
        page += 1
    return items


def fetch_products():
    return _pages(f"/shops/{common.shop_id()}/products.json")


def fetch_orders():
    return _pages(f"/shops/{common.shop_id()}/orders.json")


def fetch_etsy():
    if not (env("ETSY_API_KEY") and env("ETSY_SHOP_ID")):
        return {}
    out, offset = {}, 0
    while offset < 500:
        data = common.etsy_get(f"/shops/{env('ETSY_SHOP_ID')}/listings/active", {"limit": 100, "offset": offset})
        rows = data.get("results", [])
        for r in rows:
            pr = r.get("price") or {}
            amount = (pr.get("amount") or 0) / (pr.get("divisor") or 100)
            out[str(r["listing_id"])] = {"views": r.get("views", 0), "favs": r.get("num_favorers", 0), "price": amount}
        if len(rows) < 100:
            break
        offset += 100
    return out


def load_log_map():
    if not LOG.exists():
        return {}
    with LOG.open(encoding="utf-8") as f:
        return {r["printify_product_id"]: r for r in csv.DictReader(f) if r.get("printify_product_id")}


def age_days(iso):
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00").replace("+0000", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).days
    except (ValueError, TypeError):
        return 0


def orders_by_product(orders):
    stats = {}
    for o in orders:
        status = str(o.get("status", "")).lower()
        for li in o.get("line_items", []):
            s = stats.setdefault(str(li.get("product_id")), {"qty": 0, "bad": 0})
            s["qty"] += int(li.get("quantity", 1) or 1)
            if status in BAD_ORDER or str(li.get("status", "")).lower() in BAD_ORDER:
                s["bad"] += 1
    return stats


def stuck_orders(orders):
    limit = env_int("STUCK_ORDER_DAYS", 10)
    out = []
    for o in orders:
        status = str(o.get("status", "")).lower()
        if status in ("in-production", "pending"):
            age = age_days(o.get("created_at"))
            if age > limit:
                out.append({"id": str(o.get("id", ""))[:8], "status": status, "age": age,
                            "title": str(o.get("title", ""))[:40]})
    return out


def diagnose(product, etsy, ord_stats, log_row, market_high):
    issues = []
    pid = str(product.get("id"))
    ext = product.get("external") or {}
    age = age_days(product.get("created_at"))
    o = ord_stats.get(pid, {"qty": 0, "bad": 0})

    if not ext.get("id"):
        if age >= 1:
            issues.append(("high", f"Etsy par publish nahi hua ({age} din se draft). Printify mein Publish dabao, ya AUTO_PUBLISH=true karo."))
        return issues

    e = etsy.get(str(ext["id"]))
    if e:
        views, favs = e["views"], e["favs"]
        if age >= 7 and views < 20:
            issues.append(("high", f"Traffic bahut kam ({views} views, {age} din): title/tags (SEO), pehli photo aur Pinterest/Instagram promotion par kaam karo."))
        elif views >= 50 and favs / max(views, 1) < 0.02:
            issues.append(("medium", f"{views} views par sirf {favs} favorites: pehli mockup photo ya price kamzor hai. Naye mockup/photos try karo."))
        if views >= 100 and o["qty"] == 0 and age >= 14:
            issues.append(("high", f"{views} views par 0 sale: price, shipping ya reviews ka masla. Price thoda kam karke dekho."))
        if market_high and e["price"] > market_high * 1.05:
            issues.append(("medium", f"Etsy price ${e['price']:.2f} market ki upar hadd (${market_high:.0f}) se zyada hai."))
    elif etsy:
        issues.append(("info", "Is listing ka Etsy data nahi mila (shayad inactive/expired ho)."))
    if o["bad"]:
        issues.append(("high", f"{o['bad']} order mein fulfilment problem (on-hold/cancelled/payment). Printify > Orders check karo."))
    if o["qty"] == 0 and age >= 21 and not e:
        issues.append(("info", f"{age} din mein 0 order."))
    return issues


def build_report(products, orders, etsy, log_map, market_highs):
    ord_stats = orders_by_product(orders)
    rows, counts = [], {"high": 0, "medium": 0, "info": 0}
    published = 0
    for p in products:
        pid = str(p.get("id"))
        lr = log_map.get(pid, {})
        issues = diagnose(p, etsy, ord_stats, lr, market_highs.get(lr.get("product_key", "")))
        if (p.get("external") or {}).get("id"):
            published += 1
        for sev, _ in issues:
            counts[sev] += 1
        rows.append({"id": pid, "title": p.get("title", "")[:80], "key": lr.get("product_key", ""),
                     "orders": ord_stats.get(pid, {}).get("qty", 0), "issues": issues})
    total_orders = sum(r["orders"] for r in rows)
    stuck = stuck_orders(orders)
    head = [f"# Sales report {date.today().isoformat()}", "",
            f"- Products: {len(products)} (Etsy par published: {published})",
            f"- Total orders (recent): {total_orders}",
            f"- Etsy stats: {'mile' if etsy else 'nahi mile (ETSY_API_KEY/ETSY_SHOP_ID set karo)'}",
            f"- Problems: {counts['high']} bade, {counts['medium']} medium", ""]
    if stuck:
        head.append(f"- ⚠️ **{len(stuck)} order(s) stuck** > {env_int('STUCK_ORDER_DAYS', 10)} din se production/pending mein:")
        for s in stuck[:5]:
            head.append(f"  - Order `{s['id']}` '{s['title']}' — {s['age']} din se `{s['status']}`")
        head.append("")
    if not products:
        head.append("Printify shop mein koi product nahi. Pehle pipeline chalao.")
    elif published == 0:
        head.append("**Sabse badi problem:** koi bhi product Etsy par live nahi hai, isliye sale ka sawal hi nahi.")
    body = []
    for r in rows:
        if r["issues"]:
            body.append(f"## {r['title']} ({r['key'] or 'product'}, {r['orders']} orders)")
            body += [f"- [{sev}] {txt}" for sev, txt in r["issues"]]
            body.append("")
    return "\n".join(head + body), rows, counts


def action_plan(rows, counts):
    flat = [f"{r['title']}: " + " | ".join(t for _, t in r["issues"]) for r in rows if r["issues"]][:15]
    if not flat:
        return "Abhi koi bada masla nahi dikha. Naye designs banate raho aur Pinterest par daalo."
    try:
        return common.gemini_text(
            "You are an Etsy print-on-demand coach. Based on these problems, write the 5 most important actions in "
            "simple Hinglish (Roman Urdu/Hindi mixed with English), numbered, short, practical, no fluff:\n" + "\n".join(flat))
    except Exception as e:
        print(f"action plan (Gemini) fail: {e}")
        return "Sabse pehle 'high' wali problems theek karo (publish, tags/photos, price)."


def recent_actions(limit=10):
    path = ROOT / "flop_log.csv"
    if not path.exists():
        return ""
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))[-limit:]
    if not rows:
        return ""
    lines = [f"- {r['date']} | {r['title'][:40]} | {r['action']}: {r['detail'][:90]}" for r in rows]
    return "\n## Automatic actions (flop fixer)\n" + "\n".join(lines) + "\n"


def main():
    products = fetch_products()
    try:
        orders = fetch_orders()
    except Exception as e:
        print(f"orders fetch fail: {e}")
        orders = []
    try:
        etsy = fetch_etsy()
    except Exception as e:
        print(f"Etsy stats fail (baaki report chalega): {e}")
        etsy = {}
    market_highs = {}
    try:
        from catalog import load_products
        market_highs = {p["key"]: p["market"]["high"] for p in load_products()}
    except Exception:
        pass
    report, rows, counts = build_report(products, orders, etsy, load_log_map(), market_highs)
    plan = action_plan(rows, counts)
    report += recent_actions()
    report += "\n## Action plan\n" + plan + "\n"
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "report_latest.md").write_text(report, encoding="utf-8")
    (REPORTS / f"report_{date.today().isoformat()}.md").write_text(report, encoding="utf-8")
    print(report)
    if env_bool("NOTIFY", False):
        sent = notify(f"POD report: {counts['high']} bade problems", report[:1500])
        print("Notification bheji:", ", ".join(sent) or "koi channel set nahi")


if __name__ == "__main__":
    main()
