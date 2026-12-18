import logging

from app.services.ai_client import AIError, complete

logger = logging.getLogger(__name__)


async def generate_aliases(
    category_name: str,
    display_name: str | None,
    existing_aliases: set[str],
) -> list[str]:
    """Generate alias suggestions for a category with the fast AI model.

    Returns a list of suggested aliases (lowercase, snake_case),
    filtered to avoid collisions with existing_aliases.
    """
    existing_csv = ", ".join(sorted(existing_aliases)) if existing_aliases else "(none)"
    label = display_name or category_name

    prompt = f"""Generate 5-10 common aliases/synonyms for the purchase category "{category_name}" (display name: "{label}").

Rules:
1. Return only lowercase snake_case aliases, one per line
2. Do NOT include any of these existing names/aliases: {existing_csv}
3. Think of common misspellings, abbreviations, brand names, and synonyms
4. Do NOT include the category name itself ("{category_name}")
5. Return ONLY the aliases, one per line, nothing else"""

    try:
        raw = await complete(
            [{"role": "user", "content": prompt}], fast=True, max_tokens=200
        )
        raw = raw.strip()

        aliases = []
        for line in raw.splitlines():
            alias = line.strip().lower().replace(" ", "_").replace("-", "_")
            # Remove leading bullets/numbers
            alias = alias.lstrip("0123456789.-•*) ")
            if alias and alias not in existing_aliases and alias != category_name:
                aliases.append(alias)

        return aliases
    except AIError as e:
        logger.warning("Alias generation failed for '%s': %s", category_name, e)
        return []
