"""Photos -> words the shop can search: "maroon kurta, paisley print, long sleeves".

Used twice:
  - a customer sends a product photo on WhatsApp ("yeh wala hai?"): we describe it, and the sales
    agent searches the catalogue with those words (search_products). The agent never claims the
    photo IS one of our products; it offers the closest matches with their real prices.
  - our own product photos are described once (tools/fetch_photos.py describe) and the words are
    stored with the product (attributes.look), so a customer's description can match them and the
    marketing writer has something real to say about the product's look.

Only what is visible is described: no prices, brands or sizes are guessed from a photo.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app import llm
from app.config import get_settings


class PhotoLook(BaseModel):
    is_product: bool = Field(description="true if the photo shows something a shop could sell")
    item: str = Field(default="", description="what it is in 1-3 words, e.g. 'kurta', 'charger', 'bread'")
    colour: str = Field(default="", description="main colour(s), plain words, e.g. 'maroon', 'white'")
    details: str = Field(default="", description="visible details: print, fabric look, sleeves, shape")
    search_words: str = Field(default="", description="2-4 words: colour + item, e.g. 'maroon kurta'")
    summary: str = Field(default="", description="one short sentence describing the item")


PROMPT = """Describe the product in this photo for a small Pakistani shop's catalogue search.
Describe only what you can see: the item, its colour(s) and visible details (print, embroidery,
sleeves, shape, packaging). Do not guess prices, brands, sizes or where it was bought.
Use common shop words (kurta, shalwar, dupatta, shawl, lawn suit, frock, trousers, phone cover,
charger, cable, earbuds, bread, eggs, milk, biscuits, patty, cake...).
{categories}If the photo does not show a product (a selfie, a screenshot of text, a landscape), set
is_product=false."""


def describe(image: bytes, mime: str, *, categories: list[str] | None = None, session=None, business_id=None):
    """Return (PhotoLook, info about the AI call). Raises llm.LLMError if the AI cannot answer."""
    hint = f"This shop's product categories: {', '.join(categories)}.\n" if categories else ""
    return llm.ask_json(
        PhotoLook,
        [llm.image_part(image, mime), PROMPT.format(categories=hint)],
        feature="photo_search",
        model=get_settings().llm_vision_model,
        session=session,
        business_id=business_id,
    )


def as_customer_message(look: PhotoLook, caption: str) -> str:
    """What the sales agent reads when a customer sends a photo."""
    said = f' and wrote: "{caption}"' if caption.strip() else ""
    if not look.is_product:
        return f"(The customer sent a photo that does not show a product{said}.)"
    return (
        f"(The customer sent a photo{said}. The photo shows: {look.summary} "
        f"Search the catalogue with: {look.search_words or (look.colour + ' ' + look.item).strip()}. "
        f"Other details in the photo: {look.details or 'none'}. Offer the closest products; do not "
        "say the photo is one of our products unless the names clearly match.)"
    )
