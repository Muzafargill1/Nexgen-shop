"""Printify ke IDs dhoondhne ke liye.

python find_catalog.py shops
python find_catalog.py blueprints "t-shirt"
python find_catalog.py providers BLUEPRINT_ID
python find_catalog.py variants BLUEPRINT_ID PROVIDER_ID
"""
import sys

from common import format_shops, printify


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    cmd = args[0]
    if cmd == "shops":
        shops = printify("GET", "/shops.json")
        print("ID | Shop Name | Channel")
        print("-" * 32)
        print(format_shops(shops))
        if shops:
            print("\nPRINTIFY_SHOP_ID secret mein sirf ID number (pehla number) daalo.")
    elif cmd == "blueprints":
        q = " ".join(args[1:]).lower()
        for b in printify("GET", "/catalog/blueprints.json"):
            if q in b["title"].lower():
                print(b["id"], "|", b["title"], "|", b.get("brand"))
    elif cmd == "providers":
        for p in printify("GET", f"/catalog/blueprints/{args[1]}/print_providers.json"):
            print(p["id"], "|", p["title"])
    elif cmd == "variants":
        data = printify("GET", f"/catalog/blueprints/{args[1]}/print_providers/{args[2]}/variants.json")
        for v in data["variants"]:
            print(v["id"], "|", v["title"])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
