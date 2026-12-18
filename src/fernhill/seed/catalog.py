"""The Fernhill product catalogue. Hand-written so the products read like a real store's.

Flags mirror the policies in data/kb: `oversized` ships by freight, `final_sale` and
`consumable` cannot be returned, `restricted_intl` cannot ship abroad, and a clearance
discount of 50% or more makes an item final sale.
"""

from __future__ import annotations

APPAREL_SIZES = ["XS", "S", "M", "L", "XL"]
BOOT_SIZES = ["7", "8", "8.5", "9", "9.5", "10", "10.5", "11", "12"]

# (sku, name, brand, category, price, weight_lb, flags, colours, description)
_ROWS: list[tuple[str, str, str, str, float, float, set[str], list[str], str]] = [
    # Jackets and shells
    ("FH-JKT-101", "Stormline 3L Rain Shell", "Fernhill", "jackets", 229.00, 0.9, set(), ["Slate", "Moss", "Ember"],
     "Three-layer waterproof shell with pit zips and a helmet-compatible hood. Regular fit."),
    ("FH-JKT-102", "Cinder Down Hoody", "Fernhill", "jackets", 219.00, 0.8, set(), ["Black", "Rust", "Glacier"],
     "800-fill responsibly sourced down hoody that packs into its own pocket. Slim fit."),
    ("FH-JKT-103", "Highpass Expedition Parka", "Fernhill", "jackets", 449.00, 2.6, set(), ["Black", "Deep Teal"],
     "Box-baffled 850-fill parka rated for sustained cold. Relaxed fit, two-way zip."),
    ("FH-JKT-104", "Drift Windbreaker", "Fernhill", "jackets", 89.00, 0.3, set(), ["Fog", "Marigold", "Ink"],
     "Featherweight wind shell with a water-repellent finish. Regular fit."),
    ("FH-JKT-105", "Tarn Softshell Jacket", "Fernhill", "jackets", 159.00, 1.1, set(), ["Charcoal", "Olive"],
     "Stretch-woven softshell for cool, dry days on the move. Regular fit."),
    ("HD-JKT-201", "Halden Fjord Insulated Jacket", "Halden", "jackets", 319.00, 1.4, set(), ["Navy", "Stone"],
     "Synthetic-insulated jacket that keeps warming when wet. Regular fit."),
    ("FH-JKT-106", "Stormline 3L Rain Shell, 2025 colours", "Fernhill", "jackets", 229.00, 0.9, {"clearance:55"}, ["Plum"],
     "Last season's colour of the Stormline shell. Clearance, final sale."),
    # Mid and base layers
    ("FH-MID-110", "Lowland Grid Fleece", "Fernhill", "layers", 99.00, 0.7, set(), ["Heather Grey", "Pine", "Clay"],
     "Grid-backed fleece pullover that breathes on climbs. Slim fit."),
    ("FH-MID-111", "Kestrel Merino Half-Zip", "Fernhill", "layers", 119.00, 0.5, set(), ["Black", "Oat", "Lake"],
     "Midweight merino half-zip for layering. Slim fit."),
    ("FH-BSE-120", "Merino 200 Base Layer Top", "Fernhill", "base-layers", 79.00, 0.4, {"hygiene"}, ["Black", "Heather Blue"],
     "200 gsm merino crew. Not returnable once the packaging has been opened."),
    ("FH-BSE-121", "Merino 200 Base Layer Bottom", "Fernhill", "base-layers", 75.00, 0.4, {"hygiene"}, ["Black"],
     "200 gsm merino leggings. Not returnable once the packaging has been opened."),
    ("FH-SOX-125", "Trail Crew Merino Socks, 3-pack", "Fernhill", "base-layers", 39.00, 0.3, {"hygiene"}, ["Assorted"],
     "Cushioned merino-blend hiking socks. Not returnable once the packaging has been opened."),
    # Trousers
    ("FH-PNT-130", "Switchback Trek Pants", "Fernhill", "pants", 109.00, 0.8, set(), ["Graphite", "Khaki"],
     "Stretch nylon hiking trousers with zipped thigh pockets. Regular fit."),
    ("FH-PNT-131", "Stormline Rain Pants", "Fernhill", "pants", 139.00, 0.7, set(), ["Black"],
     "Full side-zip waterproof overtrousers that go on over boots."),
    ("TS-PNT-230", "Tessel Alpine Softshell Pants", "Tessel", "pants", 189.00, 1.0, set(), ["Black", "Steel"],
     "Reinforced softshell trousers for scrambling and ski touring."),
    # Footwear
    ("FH-BT-140", "Ridgewalker Leather Hiking Boot", "Fernhill", "footwear", 239.00, 3.1, set(), ["Chestnut", "Dark Earth"],
     "Full-grain leather boot with a resoleable sole. Runs half a size small."),
    ("FH-BT-141", "Ridgewalker Mid Waterproof Boot", "Fernhill", "footwear", 189.00, 2.6, set(), ["Granite", "Forest"],
     "Mid-height waterproof boot for three-season trails. Runs half a size small."),
    ("FH-SH-142", "Fleetfoot Trail Runner", "Fernhill", "footwear", 139.00, 1.3, set(), ["Citrus", "Shadow", "Tide"],
     "Rock-plated trail running shoe. True to size."),
    ("RB-BT-240", "Ridgeback Glacier Mountaineering Boot", "Ridgeback", "footwear", 529.00, 4.4, set(), ["Orange/Black"],
     "Insulated, crampon-compatible mountaineering boot for winter ascents."),
    ("FH-SD-143", "Creekside Sandal", "Fernhill", "footwear", 69.00, 1.0, {"clearance:30"}, ["Sand", "Black"],
     "Strapped water sandal with a grippy outsole. Reduced, still returnable."),
    # Packs
    ("FH-PK-150", "Waypoint 24 Daypack", "Fernhill", "packs", 99.00, 1.6, set(), ["Slate", "Rust", "Spruce"],
     "24-litre daypack with a ventilated back panel and hydration sleeve."),
    ("FH-PK-151", "Longhaul 55 Backpack", "Fernhill", "packs", 259.00, 3.9, set(), ["Spruce", "Black"],
     "55-litre backpacking pack with an adjustable torso length."),
    ("FH-PK-152", "Longhaul 70 Expedition Pack", "Fernhill", "packs", 319.00, 4.6, set(), ["Black"],
     "70-litre load hauler with a removable lid that becomes a summit pack."),
    ("FH-PK-153", "Sidekick Hip Pack", "Fernhill", "packs", 45.00, 0.5, set(), ["Marigold", "Ink", "Fog"],
     "3-litre hip pack with a bottle sleeve."),
    ("FH-DB-154", "Drybag Set, 5/10/20 L", "Fernhill", "packs", 42.00, 0.6, set(), ["Assorted"],
     "Three roll-top dry bags in graduated sizes."),
    # Tents and shelter
    ("FH-TNT-160", "Skyline 2 Backpacking Tent", "Fernhill", "tents", 379.00, 3.4, set(), ["Sage"],
     "Two-person, two-door freestanding tent with a 3 lb 6 oz trail weight."),
    ("FH-TNT-161", "Skyline 3 Backpacking Tent", "Fernhill", "tents", 459.00, 4.3, set(), ["Sage"],
     "Three-person version of the Skyline with two vestibules."),
    ("FH-TNT-162", "Homestead 6 Family Tent", "Fernhill", "tents", 549.00, 24.0, {"oversized"}, ["Sand/Grey"],
     "Six-person standing-height cabin tent. Ships by freight."),
    ("FH-TRP-163", "Canopy Tarp 10 x 10", "Fernhill", "tents", 119.00, 1.9, set(), ["Olive"],
     "Silnylon tarp with eight reinforced tie-out points."),
    ("FH-FTP-164", "Skyline 2 Footprint", "Fernhill", "tents", 49.00, 0.5, set(), ["Grey"],
     "Fitted groundsheet for the Skyline 2."),
    # Sleep
    ("FH-SLP-170", "Nightfall 20 Down Sleeping Bag", "Fernhill", "sleep", 329.00, 2.1, set(), ["Midnight"],
     "Comfort rating 30°F, limit rating 20°F (ISO 23537). 800-fill down."),
    ("FH-SLP-171", "Nightfall 0 Down Sleeping Bag", "Fernhill", "sleep", 469.00, 3.0, set(), ["Midnight"],
     "Comfort rating 12°F, limit rating 0°F (ISO 23537). 850-fill down with a draft collar."),
    ("FH-SLP-172", "Campfire 35 Synthetic Sleeping Bag", "Fernhill", "sleep", 129.00, 2.8, set(), ["Rust", "Pine"],
     "Comfort rating 43°F, limit rating 35°F (ISO 23537). Roomy rectangular cut."),
    ("FH-PAD-173", "Cloudrest Insulated Sleeping Pad", "Fernhill", "sleep", 169.00, 1.1, set(), ["Amber"],
     "Inflatable pad with an R-value of 4.2. Includes pump sack."),
    ("FH-PLW-174", "Packable Camp Pillow", "Fernhill", "sleep", 35.00, 0.3, set(), ["Grey"],
     "Compressible foam-fill pillow with a washable cover."),
    # Cooking
    ("FH-STV-220", "Emberlight 2-Burner Camp Stove", "Fernhill", "cooking", 149.00, 9.5, {"restricted_intl", "discontinued"}, ["Graphite"],
     "Two-burner propane camp stove. Sold March to August 2026; superseded by FH-STV-221."),
    ("FH-STV-221", "Emberlight 2-Burner Camp Stove, revised", "Fernhill", "cooking", 159.00, 9.6, {"restricted_intl"}, ["Graphite"],
     "Two-burner propane camp stove with the revised regulator fitting."),
    ("FH-STV-222", "Pocketflame Backpacking Stove", "Fernhill", "cooking", 59.00, 0.2, {"restricted_intl"}, ["Titanium"],
     "2.6 oz canister stove that boils a litre in about three and a half minutes."),
    ("FH-FUL-223", "Isobutane Fuel Canister, 230 g", "Fernhill", "cooking", 7.50, 0.8, {"consumable", "restricted_intl", "ground_only"}, ["n/a"],
     "Four-season fuel blend. Final sale; ships by ground within the contiguous US only."),
    ("FH-CKW-224", "Trailhead Cookset for Two", "Fernhill", "cooking", 79.00, 1.4, set(), ["Anodised Grey"],
     "Nesting pot, pan, two bowls and two insulated mugs."),
    ("FH-FD-225", "Freeze-Dried Meal Sampler, 6 pouches", "Fernhill", "cooking", 54.00, 1.7, {"consumable"}, ["n/a"],
     "Six two-serving dinners. Final sale."),
    ("FH-WTR-226", "Clearstream Squeeze Water Filter", "Fernhill", "cooking", 44.00, 0.2, set(), ["Blue"],
     "0.1 micron hollow-fibre filter with a one-litre soft flask."),
    ("FH-WTR-227", "Water Treatment Tablets, 30-pack", "Fernhill", "cooking", 12.00, 0.1, {"consumable"}, ["n/a"],
     "Chlorine dioxide tablets. Final sale."),
    # Lighting, optics, navigation
    ("LP-LGT-250", "Lumen & Pine Beacon 450 Headlamp", "Lumen & Pine", "lighting", 59.00, 0.2, set(), ["Black", "Coral"],
     "450-lumen rechargeable headlamp with a red night-vision mode."),
    ("LP-LGT-251", "Lumen & Pine Hearth Lantern", "Lumen & Pine", "lighting", 49.00, 0.6, set(), ["Brass"],
     "Warm-white rechargeable lantern that doubles as a power bank."),
    ("CV-OPT-260", "Corvid 8x42 Binoculars", "Corvid Optics", "optics", 349.00, 1.5, set(), ["Green"],
     "Waterproof, nitrogen-purged roof-prism binoculars."),
    ("CV-OPT-261", "Corvid Compact 10x25 Binoculars", "Corvid Optics", "optics", 129.00, 0.6, set(), ["Black"],
     "Pocketable binoculars for travel and trail."),
    ("NW-GPS-270", "Northwall Pathfinder GPS Watch", "Northwall", "electronics", 399.00, 0.2, set(), ["Graphite", "Sand"],
     "Multi-band GPS watch with offline topo maps and 20 days of battery."),
    # Climbing and safety
    ("FH-CLM-180", "Arete Climbing Harness", "Fernhill", "climbing", 79.00, 0.8, {"safety_gear"}, ["Blue/Grey"],
     "All-round harness with four gear loops. Cannot be returned once used."),
    ("FH-CLM-181", "Summit Helmet", "Fernhill", "climbing", 69.00, 0.7, {"safety_gear"}, ["White", "Orange"],
     "Hybrid foam and shell climbing helmet. Cannot be returned once used."),
    ("FH-KNF-182", "Fieldcraft Folding Knife", "Fernhill", "tools", 64.00, 0.3, {"restricted_intl", "ground_only", "age_18"}, ["Walnut"],
     "Locking 3-inch blade. Contiguous US ground shipping only; buyers must be 18 or older."),
    ("FH-BSP-183", "Bear Spray with Holster", "Fernhill", "tools", 49.00, 0.9, {"restricted_intl", "ground_only", "age_18"}, ["n/a"],
     "9.2 oz canister with a belt holster. Contiguous US ground shipping only."),
    ("FH-POL-184", "Carbon Trekking Poles, pair", "Fernhill", "tools", 139.00, 0.9, set(), ["Black/Red"],
     "Three-section carbon poles with cork grips and flick locks."),
    # Water and big items
    ("FH-KYK-190", "Tidewater 12 Touring Kayak", "Fernhill", "paddling", 899.00, 52.0, {"oversized", "restricted_intl"}, ["Sunset", "Seafoam"],
     "12-foot rotomoulded touring kayak with two sealed hatches. Ships by freight."),
    ("FH-SUP-191", "Stillwater Inflatable Paddleboard", "Fernhill", "paddling", 549.00, 26.0, {"oversized", "restricted_intl"}, ["Aqua"],
     "10 ft 6 in inflatable board with pump, paddle and bag. Ships by freight."),
    ("FH-PFD-192", "Current Paddling Life Vest", "Fernhill", "paddling", 99.00, 1.4, set(), ["Red", "Grey"],
     "Coast Guard approved Type III vest with a high back for kayak seats."),
    ("FH-FRN-193", "Basecamp Folding Table", "Fernhill", "furniture", 129.00, 21.0, {"oversized"}, ["Aluminium"],
     "Roll-top aluminium camp table that seats six. Ships by freight."),
    ("FH-CHR-194", "Lowrider Camp Chair", "Fernhill", "furniture", 59.00, 2.2, set(), ["Pine", "Rust"],
     "Packable low-slung chair with a 300 lb capacity."),
    # Accessories and gifts
    ("FH-HAT-200", "Wool Watch Cap", "Fernhill", "accessories", 29.00, 0.2, set(), ["Charcoal", "Rust", "Cream"],
     "Ribbed merino-blend beanie."),
    ("FH-GLV-201", "Tundra Insulated Gloves", "Fernhill", "accessories", 65.00, 0.4, set(), ["Black"],
     "Waterproof insulated gloves with touchscreen fingertips."),
    ("FH-BTL-202", "Insulated Bottle, 32 oz", "Fernhill", "accessories", 38.00, 1.0, set(), ["Moss", "Ember", "Fog"],
     "Vacuum-insulated steel bottle that keeps drinks cold for 24 hours."),
    ("FH-BTL-203", "Engraved Insulated Bottle, 32 oz", "Fernhill", "accessories", 48.00, 1.0, {"personalised"}, ["Moss", "Fog"],
     "The 32 oz bottle with custom engraving. Personalised items are final sale."),
    ("FH-GC-900", "Fernhill Digital Gift Card", "Fernhill", "gift-cards", 50.00, 0.0, {"gift_card"}, ["n/a"],
     "Emailed within an hour. Never expires. Final sale."),
    ("FH-JKT-107", "Cinder Down Vest, 2025", "Fernhill", "jackets", 169.00, 0.5, {"clearance:60"}, ["Mustard"],
     "Last season's down vest. Clearance, final sale."),
]

FINAL_SALE_FLAGS = {"consumable", "gift_card", "personalised"}

# Regular (non-clearance) price drops: sku -> (price before, date it changed).
PRICE_DROPS = {"FH-JKT-102": (249.00, "2026-12-10")}


def _sizes(category: str) -> list[str]:
    if category in {"jackets", "layers", "base-layers", "pants"}:
        return APPAREL_SIZES
    if category == "footwear":
        return BOOT_SIZES
    return ["One size"]


def build_catalog() -> list[dict]:
    products = []
    for sku, name, brand, category, list_price, weight, flags, colours, description in _ROWS:
        clearance_pct = next((int(f.split(":")[1]) for f in flags if f.startswith("clearance:")), 0)
        price = round(list_price * (100 - clearance_pct) / 100, 2)
        final_sale = bool(flags & FINAL_SALE_FLAGS) or clearance_pct >= 50
        products.append(
            {
                "sku": sku,
                "name": name,
                "brand": brand,
                "fernhill_brand": brand == "Fernhill",
                "category": category,
                "list_price": list_price,
                "price": price,
                "clearance_pct": clearance_pct,
                "final_sale": final_sale,
                "opened_not_returnable": "hygiene" in flags,
                "used_not_returnable": "safety_gear" in flags,
                "oversized": "oversized" in flags,
                "restricted_international": "restricted_intl" in flags,
                "ground_only": "ground_only" in flags,
                "discontinued": "discontinued" in flags,
                "previous_price": PRICE_DROPS.get(sku, (None, None))[0],
                "price_changed_on": PRICE_DROPS.get(sku, (None, None))[1],
                "weight_lb": weight,
                "sizes": _sizes(category),
                "colours": colours,
                "description": description,
            }
        )
    return products
