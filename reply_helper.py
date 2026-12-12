"""Customer message paste karo, AI reply ka draft deta hai. Aap review karke Etsy mein bhejo.

Chalane ke liye: python reply_helper.py
shop_policies.txt mein apni shipping/refund policy likho.
"""
from pathlib import Path

from common import gemini_text

POLICY_FILE = Path(__file__).parent / "shop_policies.txt"


def main():
    policies = POLICY_FILE.read_text(encoding="utf-8") if POLICY_FILE.exists() else "(policies not provided)"
    print("Customer ka message paste karo, phir ek khali line + Enter. Band karne ke liye sirf 'q'.")
    while True:
        lines = []
        while True:
            line = input()
            if line.strip().lower() == "q" and not lines:
                return
            if not line.strip() and lines:
                break
            lines.append(line)
        prompt = f"""You write replies for a small Etsy print-on-demand shop.
Shop policies:
{policies}

Rules: be warm, short, clear. Never promise anything not in the policies.
If the buyer is angry, asks for a refund outside policy, mentions legal action or chargeback,
start your reply with 'NEEDS HUMAN:' and a one-line reason, then still give a careful draft.
Reply in the buyer's language.

Buyer message:
{chr(10).join(lines)}
"""
        print("\n--- DRAFT ---\n" + gemini_text(prompt) + "\n-------------\n")


if __name__ == "__main__":
    main()
