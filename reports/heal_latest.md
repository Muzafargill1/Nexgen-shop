# Self-heal report 2026-12-20

- Products: 21 (Etsy live: 0)
- Orders: 0
- Pending ideas: 2
- Recent image failures: 1

## Decisions
- **no_live_products** -> `recommend_publish`: koi product Etsy par live nahi; AUTO_PUBLISH=true ya HEAL_PUBLISH_DRAFTS=true karo
- **image_failures** -> `trends_and_procedural_fallback`: 1 art failure recent; procedural fallback active, trends refresh
- **low_ideas** -> `refill_failed`: trends/static ne ideas nahi diye
