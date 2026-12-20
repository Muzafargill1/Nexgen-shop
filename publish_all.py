"""Printify ke saare draft products ko Etsy par auto-publish karo."""
import analyze
import common
from common import env_bool


def _shop_id():
    return common.shop_id()


def publish_product(pid):
    flags = {k: True for k in ("title", "description", "images", "variants", "tags", "keyfeatures", "shipping_template")}
    common.printify("POST", f"/shops/{_shop_id()}/products/{pid}/publish.json", json=flags)


def main():
    if not env_bool("PUBLISH_EXISTING", True):
        print("PUBLISH_EXISTING=false -> purane drafts publish nahi kiye")
        return 0
    try:
        products = analyze.fetch_products()
    except Exception as e:
        print(f"publish_all: products fetch fail ({str(e)[:150]}). Kuch change nahi kiya.")
        return 0

    drafts = [p for p in products if not ((p.get("external") or {}).get("id"))]
    print(f"publish_all: total {len(products)}, drafts {len(drafts)}")
    ok, fail = 0, 0
    for p in drafts:
        pid = str(p.get("id"))
        title = (p.get("title") or "")[:60]
        try:
            publish_product(pid)
            ok += 1
            print(f"  [publish] {title}")
        except Exception as e:
            fail += 1
            print(f"  [publish FAIL] {title}: {str(e)[:150]}")
    print(f"publish_all: published {ok}, failed {fail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
