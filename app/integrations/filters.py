"""Shared SMB prospect quality filter for all discovery sources.

Excludes global/national enterprise retail chains, fast-food franchises, mega hotel
brands, marketplaces, and directories so campaigns focus on independent SMBs.
"""
from __future__ import annotations

SKIP_DOMAIN_PARTS: tuple[str, ...] = (
    # Search / social / encyclopedias
    "duckduckgo.com", "google.com", "bing.com", "yahoo.com", "wikipedia.org",
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com",
    "youtube.com", "tiktok.com", "pinterest.com", "reddit.com", "medium.com", "quora.com",
    "wa.me", "whatsapp.com", "linktr.ee", "vmartretail.com", "gocolors.com",
    # Marketplaces / directories / aggregators
    "amazon.", "flipkart.com", "myntra.com", "ajio.com", "nykaa.com", "meesho.com",
    "zomato.com", "swiggy.com", "talabat.com", "justdial.com", "indiamart.com",
    "sulekha.com", "yelp.com", "tripadvisor.", "clutch.co", "goodfirms.co",
    "glassdoor.com", "indeed.com", "bayut.com", "propertyfinder.", "dubizzle.com",
    "booking.com", "agoda.com", "airbnb.", "makemytrip.com", "expedia.",
    # Enterprise retail & fashion chains
    "vanheusenindia.com", "lifestylestores.com", "bombaydyeing.com", "titan.co.in",
    "tanishq.co.in", "grtjewels.com", "pantaloons.com", "westside.com",
    "shoppersstop.com", "maxfashion.", "fabindia.com", "relianceretail.com",
    "myraymond.com", "peterengland.com", "allensolly.com", "louisphilippe.com",
    "zara.com", "hm.com", "uniqlo.com", "nike.com", "adidas.", "puma.com",
    "levi.", "marksandspencer.", "ikea.com", "carrefour", "luluhypermarket",
    # Fast-food & mega coffee chains
    "mcdonalds.", "kfc.", "burgerking.", "dominos.", "pizzahut.", "starbucks.",
    "costa.co", "subway.com", "dunkindonuts.", "timhortons.",
    # Mega hotel / travel portals & news / magazines
    "marriott.com", "hilton.com", "hyatt.com", "radissonhotels.com",
    "accor.com", "tajhotels.com", "itchotels.com", "oberoihotels.com",
    "thomascook.", "akbartravels.", "yatra.com", "cleartrip.", "goibibo.",
    "indulgexpress.", "foundersfeed.", "yourstory.com", "inc42.com",
    "economictimes.", "thehindu.com", "timesofindia.", "hindustantimes.",
    "deccanherald.", "livemint.com", "forbes", "medium.com", "substack.com",
)

SKIP_NAME_PATTERNS: tuple[str, ...] = (
    "van heusen", "raymond", "lifestyle", "pantaloons", "westside", "shoppers stop",
    "max fashion", "reliance trends", "reliance digital", "fabindia", "bombay dyeing",
    "titan world", "tanishq", "peter england", "allen solly", "louis philippe",
    "h&m", "zara", "uniqlo", "nike", "adidas", "puma", "levi's", "levis",
    "marks & spencer", "ikea", "carrefour", "lulu hypermarket",
    "mcdonald", "kfc", "burger king", "domino's", "dominos", "pizza hut",
    "starbucks", "costa coffee", "subway", "dunkin", "tim hortons",
    "marriott", "hilton", "hyatt", "sheraton", "radisson", "novotel", "ibis",
    "grt jewellers", "co-optex", "naidu hall", "chennai silks", "pothys", "saravana stores",
    "thomas cook", "akbar travels", "girls trip", "year-old son", "ecommerce platform for",
    "business hotels with",
)


def is_big_chain_or_skip(company_name: str = "", domain: str = "") -> bool:
    """Return True if a lead is a directory, marketplace, or major enterprise chain."""
    dom = str(domain or "").strip().lower()
    if dom:
        if any(part in dom for part in SKIP_DOMAIN_PARTS):
            return True
    name = str(company_name or "").strip().lower()
    if name:
        if any(pat in name for pat in SKIP_NAME_PATTERNS):
            return True
        if name in ("costa", "titan", "reliance", "apple", "samsung"):
            return True
    return False
