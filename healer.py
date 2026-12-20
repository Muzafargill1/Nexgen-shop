"""Self-healing brain: no orders / image failures / low ideas / stuck orders / cost drift -> khud decision."""
import csv
import json
from datetime import date, datetime, timedelta

import analyze
import common
from common import ROOT, env, env_bool, env_int

DECISIONS = ROOT / "decisions_log.csv"
STATE = ROOT / "heal_state.json"
REPORTS = ROOT / "reports"
PENDING = ROOT / "pending_ideas.json"
ART_FAILURES = ROOT / "art_failures.csv"
FIELDS = ["date", "problem", "decision", "detail"]


def today():
    return date.today()


def _load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _save_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def log_decision(problem, decision, detail):
    new = not DECISIONS.exists()
    with DECISIONS.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({"date": today().isoformat(), "problem": problem, "decision": decision, "detail": str(detail)[:500]})


def _past_slugs():
    slugs = set()
    log = ROOT / "products_log.csv"
    if log.exists():
        try:
            with log.open(encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if r.get("slug"):
                        slugs.add(r["slug"])
        except OSError:
            pass
    for i in _load_json(PENDING, []):
        if isinstance(i, dict) and i.get("slug"):
            slugs.add(i["slug"])
    return slugs


def _append_ideas(new_ideas):
    pending = _load_json(PENDING, [])
    slugs = _past_slugs()
    added = 0
    for idea in new_ideas:
        if not isinstance(idea, dict) or not idea.get("slogan"):
            continue
        slug = idea.get("slug") or "idea"
        if slug in slugs:
            slug = f"{slug}-{today():%m%d}"
        if slug in slugs:
            slug = f"{slug}-{len(pending) + added}"
        idea["slug"] = slug
        idea.setdefault("done", [])
        slugs.add(slug)
        pending.append(idea)
        added += 1
    if added:
        _save_json(PENDING, pending)
    return added


def _publish_drafts(products, log_map):
    flags = {k: True for k in ("title", "description", "images", "variants", "tags", "keyfeatures", "shipping_template")}
    shop = common.shop_id()
    done = 0
    for p in products:
        pid = str(p.get("id"))
        if (p.get("external") or {}).get("id"):
            continue
        if pid not in log_map:
            continue
        try:
            common.printify("POST", f"/shops/{shop}/products/{pid}/publish.json", json=flags)
            done += 1
        except Exception as e:
            log_decision("draft_publish", "failed", f"{pid}: {str(e)[:150]}")
    return done


def _recent_art_failures(days=2):
    if not ART_FAILURES.exists():
        return 0
    cutoff = today() - timedelta(days=days)
    n = 0
    try:
        with ART_FAILURES.open(encoding="utf-8") as f:
            for r in csv.DictReader(f):
                try:
                    if date.fromisoformat(r.get("date", "")) >= cutoff:
                        n += 1
                except ValueError:
                    continue
    except OSError:
        return 0
    return n


def _cost_drift(products):
    pct = env_int("COST_DRIFT_PCT", 5) / 100.0
    log_map = analyze.load_log_map()
    drifts = []
    for p in products:
        if not (p.get("external") or {}).get("id"):
            continue
        pid = str(p.get("id"))
        lr = log_map.get(pid, {})
        try:
            logged_cost = float(lr.get("cost_max", 0) or 0)
        except (ValueError, TypeError):
            continue
        if logged_cost <= 0:
            continue
        current_max = 0.0
        for v in p.get("variants", []):
            if v.get("is_enabled") and v.get("cost"):
                current_max = max(current_max, v["cost"] / 100.0)
        if current_max > logged_cost * (1 + pct):
            drifts.append({"id": pid, "title": p.get("title", "")[:40],
                           "old": round(logged_cost, 2), "new": round(current_max, 2)})
    return drifts


def _try_trends_refresh(force=True, niche=None):
    try:
        import trends
        return bool(trends.refresh(force=force, niche=niche))
    except Exception as e:
        print(f"[heal] trends refresh fail: {e}")
        return False


def _try_refill(n, niche):
    try:
        import trends
        ideas = trends.ideas_from_trends(n, niche)
        return _append_ideas(ideas)
    except Exception as e:
        print(f"[heal] refill fail: {e}")
        return 0


def main():
    if not env_bool("HEAL_ENABLED", True):
        print("Healer band hai (HEAL_ENABLED=false)")
        return 0
    state = _load_json(STATE, {})
    niche = env("NICHE", "funny coffee lovers")
    decisions = []

    def decide(problem, decision, detail):
        decisions.append((problem, decision, detail))
        log_decision(problem, decision, detail)
        print(f"[heal] {problem} -> {decision}: {detail}")

    products, orders, fetch_err = [], [], ""
    try:
        products = analyze.fetch_products()
    except Exception as e:
        fetch_err = f"products: {str(e)[:180]}"
    if not fetch_err:
        try:
            orders = analyze.fetch_orders()
        except Exception as e:
            fetch_err = f"orders: {str(e)[:180]}"

    log_map = analyze.load_log_map() if hasattr(analyze, "load_log_map") else {}
    ord_stats = analyze.orders_by_product(orders) if orders else {}
    published = [p for p in products if (p.get("external") or {}).get("id")]
    total_orders = sum(s.get("qty", 0) for s in ord_stats.values())

    if fetch_err:
        decide("printify_data", "skip_network_actions", fetch_err)
    else:
        if products and not published:
            if env_bool("HEAL_PUBLISH_DRAFTS", False):
                try:
                    n = _publish_drafts(products, log_map)
                    decide("no_live_products", "publish_drafts", f"{n} draft publish kiye")
                except Exception as e:
                    decide("no_live_products", "publish_failed", str(e)[:180])
            else:
                decide("no_live_products", "recommend_publish",
                       "koi product Etsy par live nahi; AUTO_PUBLISH=true ya HEAL_PUBLISH_DRAFTS=true karo")

        if published and total_orders == 0:
            ages = [analyze.age_days(p.get("created_at")) for p in published]
            oldest = max(ages) if ages else 0
            if oldest >= env_int("HEAL_NO_SALES_DAYS", 10):
                decide("no_sales", "refresh_trends_and_add_ideas",
                       f"{len(published)} live products, 0 orders, sabse purana {oldest} din")
                state["force_trends"] = True

        stuck = analyze.stuck_orders(orders) if orders else []
        if stuck:
            decide("stuck_orders", "alert",
                   f"{len(stuck)} order(s) {env_int('STUCK_ORDER_DAYS', 10)}+ din se stuck: "
                   + ", ".join(f"{s['id']}({s['status']})" for s in stuck[:3]))

        drifts = _cost_drift(products)
        if drifts:
            decide("cost_drift", "alert",
                   f"{len(drifts)} product(s) ka cost badha: "
                   + ", ".join(f"{d['id'][:8]} ${d['old']}->${d['new']}" for d in drifts[:3]))

    art_bad = _recent_art_failures()
    if art_bad:
        decide("image_failures", "trends_and_procedural_fallback",
               f"{art_bad} art failure recent; procedural fallback active, trends refresh")
        state["force_trends"] = True

    pending = _load_json(PENDING, [])
    need = env_int("HEAL_MIN_PENDING", 2) - len(pending)
    force = bool(state.get("force_trends"))
    last_refill = state.get("last_refill")
    cooldown_h = env_int("HEAL_REFILL_COOLDOWN_HOURS", 20)
    can_refill = True
    if last_refill:
        try:
            elapsed = (datetime.now() - datetime.fromisoformat(last_refill)).total_seconds() / 3600
            can_refill = elapsed >= cooldown_h
        except ValueError:
            can_refill = True

    want = (need > 0) or force or (not pending)
    if want and can_refill:
        if force:
            _try_trends_refresh(force=True, niche=niche)
            state.pop("force_trends", None)
        n_new = max(need, env_int("HEAL_REFILL_IDEAS", 2) if force else 0)
        if n_new > 0:
            added = _try_refill(n_new, niche)
            if added:
                decide("low_ideas", "refill_pending_ideas", f"{added} naye ideas pending mein daale")
            else:
                decide("low_ideas", "refill_failed", "trends/static ne ideas nahi diye")
        state["last_refill"] = datetime.now().isoformat(timespec="seconds")
    elif need > 0:
        decide("low_ideas", "cooldown_wait", f"{need} ideas ki kami, cooldown {cooldown_h}h")

    _save_json(STATE, state)

    REPORTS.mkdir(exist_ok=True)
    lines = [f"# Self-heal report {today().isoformat()}", "",
             f"- Products: {len(products)} (Etsy live: {len(published)})",
             f"- Orders: {total_orders}",
             f"- Pending ideas: {len(_load_json(PENDING, []))}",
             f"- Recent image failures: {art_bad}", "", "## Decisions"]
    if decisions:
        lines += [f"- **{p}** -> `{d}`: {t}" for p, d, t in decisions]
    else:
        lines.append("- Koi problem nahi mili; sab normal.")
    (REPORTS / "heal_latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))

    if env_bool("NOTIFY", False):
        critical = [d for d in decisions if d[0] in ("stuck_orders", "cost_drift", "no_live_products")]
        if critical:
            try:
                from notify import notify
                notify("POD healer: action needed",
                       "\n".join(f"- {d[0]}: {d[2]}" for d in critical))
            except Exception as e:
                print(f"notify fail: {e}")
    return 0


if __name__ == "__main__":
    main()
