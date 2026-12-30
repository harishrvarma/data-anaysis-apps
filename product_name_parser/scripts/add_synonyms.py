"""Populate comma-separated SYNONYMS for <100-option attributes and flag AI-added rows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook

from _paths import ATTR_OPTIONS_XLSX as XLSX_PATH

# Mapping: (attribute_code, option_value) -> comma-separated synonyms
# Also supports ("*", option_value) or per-attribute rules
SYN_MAP: dict[tuple[str, str], str] = {
    # adjustable
    ("adjustable", "Adjustable"): "Adjust, Height Adjustable, Adjustable Feature",
    ("adjustable", "Adjustable Headrest"): "Power Headrest, Tilt Headrest",
    ("adjustable", "Adjustable Backrest"): "Reclining Back, Adjustable Back",
    ("adjustable", "Adjustable Footrest"): "Footrest, Extending Footrest",
    ("adjustable", "Adjustable Lumbar Support"): "Lumbar Support, Power Lumbar",
    ("adjustable", "Height"): "Height Adjustable, Adjustable Height",
    ("adjustable", "Adjustable Armrest"): "Adjustable Arms",

    # arm_style
    ("arm_style", "Armless"): "No Arms, Without Arms",
    ("arm_style", "Flared / Curved"): "Flared Arm, Curved Arm, Flared Arms",
    ("arm_style", "Pillow Top"): "Pillow Arm, Pillow Top Arm",
    ("arm_style", "Recessed"): "Recessed Arm",
    ("arm_style", "Rolled / Round"): "Rolled Arm, Round Arm, Scroll Arm",
    ("arm_style", "Square"): "Square Arm, Box Arm",
    ("arm_style", "Track"): "Track Arm, Straight Arm",
    ("arm_style", "Tuxedo"): "Tuxedo Arm",

    # back_style (missing: Backless)
    ("back_style", "Backless"): "No Back, Without Back",

    # bed_size
    ("bed_size", "Cal King"): "California King, Western King",
    ("bed_size", "Full"): "Double, Full Size",
    ("bed_size", "King"): "Eastern King, Standard King, King Size",
    ("bed_size", "Queen"): "Queen Size",
    ("bed_size", "Twin"): "Single, Twin Size",

    # bed_size_measure (missing)
    ("bed_size_measure", "Twin"): "Single, Twin Size",
    ("bed_size_measure", "Twin XL"): "Twin Extra Long, Extra Long Twin",
    ("bed_size_measure", "Queen"): "Queen Size",
    ("bed_size_measure", "King"): "Eastern King, Standard King, King Size",
    ("bed_size_measure", "Twin Over Twin"): "Twin/Twin, Twin-Over-Twin",
    ("bed_size_measure", "Twin Over Full"): "Twin/Full, Twin-Over-Full",
    ("bed_size_measure", "Twin Over Queen"): "Twin/Queen, Twin-Over-Queen",
    ("bed_size_measure", "Full Over Twin"): "Full/Twin, Full-Over-Twin",
    ("bed_size_measure", "Full Over Full"): "Full/Full, Full-Over-Full",
    ("bed_size_measure", "Full Over Queen"): "Full/Queen, Full-Over-Queen",
    ("bed_size_measure", "Queen Over Queen"): "Queen/Queen, Queen-Over-Queen",
    ("bed_size_measure", "Split Queen"): "Dual Queen",
    ("bed_size_measure", "Split King"): "Dual King",

    # bed_type (missing: Daybed)
    ("bed_type", "Daybed"): "Day Bed, Trundle Daybed",

    # chair_design (missing: Queen Anne)
    ("chair_design", "Queen Anne"): "Queen Anne Back, Cabriole",

    # chair_type (missing: Stool)
    ("chair_type", "Stool"): "Bar Stool, Counter Stool, Barstool",

    # clock_type
    ("clock_type", "Floor Clock"): "Grandfather Clock, Tall Clock",
    ("clock_type", "Mantel Clock"): "Shelf Clock, Mantle Clock",
    ("clock_type", "Table Clock"): "Desk Clock, Tabletop Clock",
    ("clock_type", "Wall Clock"): "Hanging Clock",

    # color_gen
    ("color_gen", "Beige"): "Tan, Sand, Oatmeal, Khaki, Taupe",
    ("color_gen", "Black"): "Ebony, Onyx, Jet Black, Charcoal Black",
    ("color_gen", "Blue"): "Cobalt, Indigo, Sky Blue, Slate Blue, Sapphire",
    ("color_gen", "Brass"): "Antique Brass, Brushed Brass, Aged Brass",
    ("color_gen", "Bronze"): "Oil Rubbed Bronze, Antique Bronze",
    ("color_gen", "Brown"): "Espresso, Walnut, Chestnut, Mocha, Mahogany, Chocolate",
    ("color_gen", "Chrome"): "Polished Chrome, Brushed Chrome",
    ("color_gen", "Clear"): "Transparent",
    ("color_gen", "Copper"): "Rose Gold, Aged Copper",
    ("color_gen", "Cream"): "Ivory, Off White, Off-White, Eggshell, Vanilla",
    ("color_gen", "Gold"): "Champagne Gold, Champagne, Brushed Gold, Gilded",
    ("color_gen", "Gray"): "Grey, Charcoal, Slate, Ash, Pewter, Heather Gray",
    ("color_gen", "Green"): "Sage, Emerald, Forest Green, Mint, Moss",
    ("color_gen", "Iron"): "Wrought Iron, Cast Iron, Dark Iron",
    ("color_gen", "Mirror"): "Mirrored, Reflective",
    ("color_gen", "Natural"): "Unfinished, Blonde, Wheat",
    ("color_gen", "Navy"): "Navy Blue, Dark Blue, Midnight Blue",
    ("color_gen", "Nickel"): "Brushed Nickel, Satin Nickel, Polished Nickel",
    ("color_gen", "Olive"): "Olive Green, Army Green",
    ("color_gen", "Orange"): "Terracotta, Rust, Tangerine, Coral",
    ("color_gen", "Pink"): "Blush, Rose, Dusty Pink, Mauve",
    ("color_gen", "Purple"): "Plum, Lavender, Violet, Eggplant",
    ("color_gen", "Red"): "Burgundy, Crimson, Wine, Cherry Red, Scarlet",
    ("color_gen", "Silver"): "Metallic Silver, Brushed Silver, Pewter",
    ("color_gen", "Stainless Steel"): "Brushed Steel, Stainless",
    ("color_gen", "Teal"): "Turquoise, Aqua, Peacock",
    ("color_gen", "White"): "Pure White, Snow White, Alabaster, Chalk",
    ("color_gen", "Yellow"): "Mustard, Ochre, Lemon, Canary",

    # comfort_level & mattress_comfort
    ("comfort_level", "Firm"): "Supportive, Firm Feel",
    ("comfort_level", "Plush"): "Soft, Plush Feel",
    ("comfort_level", "Ultra Plush"): "Extra Soft, Pillow Soft, Ultra Soft",
    ("comfort_level", "Extra Firm"): "Ultra Firm, Very Firm",
    ("comfort_level", "Medium"): "Medium Firm, Balanced, Medium Plush",
    ("mattress_comfort", "Firm"): "Supportive, Firm Feel",
    ("mattress_comfort", "Plush"): "Soft, Plush Feel",
    ("mattress_comfort", "Ultra Plush"): "Extra Soft, Pillow Soft, Ultra Soft",
    ("mattress_comfort", "Extra Firm"): "Ultra Firm, Very Firm",
    ("mattress_comfort", "Medium"): "Medium Firm, Balanced, Medium Plush",

    # corner_type
    ("corner_type", "LAF"): "Left Arm Facing, Left Facing, Left-Arm Facing",
    ("corner_type", "RAF"): "Right Arm Facing, Right Facing, Right-Arm Facing",

    # desk_type
    ("desk_type", "Credenza"): "Credenza Desk, Sideboard Desk",
    ("desk_type", "Hutch"): "Desk Hutch, Hutch Top",
    ("desk_type", "Desk"): "Writing Desk, Computer Desk, Executive Desk, Office Desk",

    # distress_finish
    ("distress_finish", "Distress Finish"): "Distressed, Distressed Finish, Weathered, Antiqued",

    # fill_material
    ("fill_material", "Foam"): "Foam Fill, Cushion Foam",
    ("fill_material", "High Density Foam"): "High-Density Foam, HR Foam",
    ("fill_material", "Memory Foam"): "Viscoelastic Foam, Gel Memory Foam",
    ("fill_material", "Cotton"): "Cotton Fill, Cotton Batting",
    ("fill_material", "Feather"): "Feather Down, Down Feather",
    ("fill_material", "Polyester"): "Polyfill, Polyester Fiber, Dacron",
    ("fill_material", "Polyethylene (PE)"): "Polyethylene, PE Foam",
    ("fill_material", "Polyurethane Foam"): "PU Foam, Poly Foam",

    # fireplace_option
    ("fireplace_option", "With Fireplace"): "Fireplace Included, Electric Fireplace, W/ Fireplace",
    ("fireplace_option", "Without Fireplace"): "No Fireplace, W/O Fireplace",

    # frame_material
    ("frame_material", "Acacia Wood"): "Acacia, Solid Acacia",
    ("frame_material", "Manufactured Wood"): "Engineered Wood, MDF, Particle Board, Plywood, Composite Wood",
    ("frame_material", "Solid Wood"): "Hardwood, Real Wood, Timber",
    ("frame_material", "Acrylonitrile Butadiene Styrene"): "ABS, ABS Plastic",
    ("frame_material", "Alloy Steel"): "Steel Alloy",
    ("frame_material", "Aluminium"): "Aluminum, Cast Aluminum",
    ("frame_material", "Beech Wood"): "Beech, Solid Beech",
    ("frame_material", "Carbon Steel"): "High Carbon Steel",
    ("frame_material", "Iron"): "Wrought Iron, Cast Iron",
    ("frame_material", "Mango Wood"): "Mango, Solid Mango",
    ("frame_material", "Metal"): "Metal Frame, Steel, Iron",
    ("frame_material", "Nylon"): "Nylon Frame",
    ("frame_material", "Oak Wood"): "Oak, White Oak, Red Oak",
    ("frame_material", "Pine Wood"): "Pine, Solid Pine",
    ("frame_material", "Rubberwood"): "Rubber Wood, Malaysian Oak, Hevea",
    ("frame_material", "Teak Wood"): "Teak, Solid Teak",
    ("frame_material", "Walnut Wood"): "Walnut, American Walnut",

    # key_features
    ("key_features", "No-Flip"): "No Flip, One-Sided",
    ("key_features", "Nailhead Trim"): "Nailhead, Nailheads, Studded Trim",
    ("key_features", "Power"): "Electric, Motorized",
    ("key_features", "Recliner"): "Reclining",
    ("key_features", "Removable Cover"): "Washable Cover, Zippered Cover",
    ("key_features", "Storage"): "With Storage, Built-in Storage, Hidden Storage",
    ("key_features", "Tufted"): "Button Tufted, Diamond Tufted, Channel Tufted",
    ("key_features", "Wood Trim"): "Wooden Trim, Wood Accent",
    ("key_features", "Adjustable Headrest"): "Power Headrest, Tilt Headrest",
    ("key_features", "Bluetooth"): "Bluetooth Speaker, Wireless Audio",
    ("key_features", "Buit-in USB Port"): "USB Port, USB Charger, Built-in USB",
    ("key_features", "Down Fill Cushions"): "Down Cushions, Feather Down Cushions",
    ("key_features", "Position Lock"): "Locking Position",
    ("key_features", "Power Headrest"): "Motorized Headrest, Electric Headrest",
    ("key_features", "Power Reclining"): "Power Recline, Electric Reclining",
    ("key_features", "Removable Back Cushions"): "Loose Back Cushions",
    ("key_features", "Removable Seat Cushions"): "Loose Seat Cushions",
    ("key_features", "Slipcovered"): "Slipcover, With Slipcover",
    ("key_features", "Stain Resistant"): "Stain-Resistant, Easy Clean, Performance",
    ("key_features", "USB Charging Port"): "USB Port, USB Charger, Built-in USB",
    ("key_features", "Wall Hugger/Zero Wall"): "Wall Hugger, Zero Wall, Wall Saver",

    # living_room_chair_type (missing)
    ("living_room_chair_type", "Recliners"): "Recliner, Reclining Chair",
    ("living_room_chair_type", "Swivel"): "Swivel Chair, Swivel Accent Chair",
    ("living_room_chair_type", "Chair and Ottoman"): "Chair & Ottoman, Chair w/ Ottoman",
    ("living_room_chair_type", "Theater Seating"): "Home Theater Chair, Cinema Chair",
    ("living_room_chair_type", "Accent Stools"): "Accent Stool, Ottoman Stool",
    ("living_room_chair_type", "Glider"): "Glider Chair, Nursery Glider",

    # material_group
    ("material_group", "Acrylic"): "Lucite, Plexiglass",
    ("material_group", "Aluminum"): "Aluminium, Cast Aluminum",
    ("material_group", "Bamboo"): "Bamboo Wood",
    ("material_group", "Boucle"): "Bouclé, Teddy Fabric",
    ("material_group", "Brass"): "Brushed Brass, Antique Brass",
    ("material_group", "Cane"): "Woven Cane, Rattan Cane",
    ("material_group", "Canvas"): "Cotton Canvas, Duck Cloth",
    ("material_group", "Ceramic"): "Earthenware, Stoneware",
    ("material_group", "Chenille"): "Soft Chenille",
    ("material_group", "Corduroy"): "Ribbed Corduroy",
    ("material_group", "Cotton / Cotton Blend"): "Cotton, Cotton Blend",
    ("material_group", "Crystal"): "Cut Crystal, Glass Crystal",
    ("material_group", "Denim"): "Chambray, Jean Fabric",
    ("material_group", "Fabric"): "Upholstered, Textile, Cloth",
    ("material_group", "Faux Fur"): "Fake Fur, Faux Shearling",
    ("material_group", "Faux Leather"): "PU Leather, Vegan Leather, Leatherette, Bonded Leather",
    ("material_group", "Faux Marble"): "Simulated Marble, Cultured Marble, Marble Veneer",
    ("material_group", "Suede"): "Microsuede, Faux Suede",
    ("material_group", "Fiberglass"): "Glass Fiber",
    ("material_group", "Fleece"): "Sherpa, Plush Fleece",
    ("material_group", "Foam"): "Polyurethane Foam, Cushion Foam",
    ("material_group", "Fur"): "Real Fur, Shearling",
    ("material_group", "Genuine Leather"): "Real Leather, Top Grain Leather, Full Grain Leather",
    ("material_group", "Genuine Marble"): "Real Marble, Natural Marble",
    ("material_group", "Glass"): "Tempered Glass, Clear Glass",
    ("material_group", "Iron"): "Wrought Iron, Cast Iron",
    ("material_group", "Leather Match"): "Leather/Vinyl Match",
    ("material_group", "Linen / Linen Blend"): "Linen, Linen Blend, Flax",
    ("material_group", "Marble / Granite"): "Marble, Granite, Natural Stone",
    ("material_group", "Marble Look"): "Faux Marble, Marble Finish",
    ("material_group", "Melamine"): "Laminate, Thermofoil",
    ("material_group", "Memory Foam"): "Gel Memory Foam, Viscoelastic Foam",
    ("material_group", "Mesh"): "Breathable Mesh",
    ("material_group", "Metal"): "Steel, Iron, Aluminum",
    ("material_group", "Microfiber / Microsuede"): "Microfiber, Microsuede, Suede",
    ("material_group", "Mirrored"): "Mirror, Mirrored Glass",
    ("material_group", "Mosaic"): "Tile Mosaic",
    ("material_group", "Nylon"): "Polyamide",
    ("material_group", "Performance Fabrics"): "Performance Fabric, Stain Resistant Fabric",
    ("material_group", "Plastic / Acrylic"): "Plastic, Acrylic, Polypropylene",
    ("material_group", "Polyester / Polyester Blend"): "Polyester, Poly Blend",
    ("material_group", "Polyrattan"): "PE Rattan, All-Weather Wicker, Resin Wicker",
    ("material_group", "Porcelain / China"): "Porcelain, Fine China",
    ("material_group", "Recycled Materials"): "Eco-Friendly, Reclaimed",
    ("material_group", "Resin"): "Polyresin, Cast Resin",
    ("material_group", "Rope"): "Woven Rope",
    ("material_group", "Rubber"): "Natural Rubber, Rubberwood",
    ("material_group", "Rust - Resistant Metal"): "Powder Coated Metal, Weather Resistant Metal",
    ("material_group", "Solid Wood"): "Hardwood, Real Wood",
    ("material_group", "Stainless Steel"): "Brushed Stainless",
    ("material_group", "Steel"): "Tubular Steel, Powder Coated Steel",
    ("material_group", "Stone / Concrete"): "Stone, Concrete, Travertine, Slate",
    ("material_group", "Teak"): "Teak Wood, Solid Teak",
    ("material_group", "Velvet"): "Crushed Velvet, Performance Velvet",
    ("material_group", "Vinyl"): "PVC, Faux Leather",
    ("material_group", "Wicker / Rattan"): "Wicker, Rattan, Cane",
    ("material_group", "Wire / Metal"): "Metal Wire, Wire Mesh",
    ("material_group", "Wood"): "Timber, Engineered Wood, Solid Wood",
    ("material_group", "Wool"): "100% Wool, Wool Blend",

    # mattress_height
    ("mattress_height", 'Less than 8"'): "Under 8 Inch",
    ("mattress_height", '8"-9"'): "8-9 Inch",
    ("mattress_height", '10"-11"'): "10-11 Inch",
    ("mattress_height", '12"-13"'): "12-13 Inch",
    ("mattress_height", 'More than 13"'): "Over 13 Inch",

    # mattress_position
    ("mattress_position", "On my back/side"): "Back and Side Sleeper, Combo Sleeper",
    ("mattress_position", "On my stomach"): "Stomach Sleeper",
    ("mattress_position", "On my side"): "Side Sleeper",
    ("mattress_position", "On my back"): "Back Sleeper",

    # mattress_size
    ("mattress_size", "Twin"): "Single, Twin Size",
    ("mattress_size", "Twin Long"): "Twin XL, Extra Long Twin",
    ("mattress_size", "Twin XL"): "Twin Extra Long, Twin Long",
    ("mattress_size", "Full"): "Double, Full Size",
    ("mattress_size", "Full Long"): "Full XL, Extra Long Full",
    ("mattress_size", "Queen"): "Queen Size",
    ("mattress_size", "Queen Long"): "Queen XL",
    ("mattress_size", "King"): "Eastern King, Standard King, King Size",
    ("mattress_size", "California King"): "Cal King, Western King",
    ("mattress_size", "Split Queen"): "Dual Queen",
    ("mattress_size", "Split King"): "Dual King",
    ("mattress_size", "Split California King"): "Split Cal King",

    # mattress_top
    ("mattress_top", "Tight Top"): "Tight-Top, Flat Top",
    ("mattress_top", "Pillow Top"): "Pillow-Top, Pillowtop",
    ("mattress_top", "Euro Top"): "Euro-Top, Eurotop",
    ("mattress_top", "Memory Foam Top"): "Gel Top, Foam Top",

    # mattress_type
    ("mattress_type", "Memory Foam"): "Gel Memory Foam, Foam Mattress",
    ("mattress_type", "Innerspring"): "Spring, Coil, Pocketed Coil",
    ("mattress_type", "Latex"): "Natural Latex, Latex Foam",
    ("mattress_type", "Hybrid"): "Innerspring Hybrid, Foam Hybrid",

    # orientation
    ("orientation", "Left Hand Facing"): "LAF, Left Arm Facing, Left Facing",
    ("orientation", "Right Hand Facing"): "RAF, Right Arm Facing, Right Facing",
    ("orientation", "Symmetrical"): "Equal Sides, Balanced",
    ("orientation", "Reversible"): "Convertible, Reversible Chaise",
    ("orientation", "Straight"): "Linear, Non-Chaise",

    # pillow_fill
    ("pillow_fill", "Down"): "Goose Down, Duck Down",
    ("pillow_fill", "Memory Foam"): "Shredded Memory Foam, Gel Memory Foam",
    ("pillow_fill", "Polyester / Polyfill"): "Polyfill, Polyester, Microfiber Fill",
    ("pillow_fill", "Down Alternative"): "Faux Down, Microgel",
    ("pillow_fill", "Fiber"): "Fiberfill, Hollowfiber",
    ("pillow_fill", "Foam"): "Polyurethane Foam",
    ("pillow_fill", "Latex"): "Natural Latex, Talalay Latex",
    ("pillow_fill", "Cotton"): "100% Cotton Fill",
    ("pillow_fill", "Gel Fiber"): "Cooling Gel Fiber",
    ("pillow_fill", "Wool"): "Natural Wool Fill",

    # pillow_size
    ("pillow_size", "Twin"): "Twin Size",
    ("pillow_size", "Full"): "Full Size",
    ("pillow_size", "Queen"): "Queen Size",
    ("pillow_size", "King"): "King Size",
    ("pillow_size", "California King"): "Cal King",
    ("pillow_size", "Small"): "Accent",
    ("pillow_size", "Medium"): "Standard",
    ("pillow_size", "Large"): "Oversized, Euro",
    ("pillow_size", "Standard"): "Regular, Standard Size",

    # power_option
    ("power_option", "Manual Recline"): "Manual, Non-Power, Lever Recline",
    ("power_option", "Power Recline"): "Electric Recline, Motorized Recline",

    # reclining
    ("reclining", "Reclining"): "Recliner, Recline",

    # reclining_mechanism
    ("reclining_mechanism", "Handle / Lever"): "Pull Handle, Side Lever, Latch",
    ("reclining_mechanism", "Push Back"): "Push-Back, Manual Push Back",
    ("reclining_mechanism", "Remote Control"): "Wired Remote, Wireless Remote, Wand",
    ("reclining_mechanism", "Push Button"): "Power Button, Touch Button",

    # seat_height
    ("seat_height", 'Short 16"-23"'): "Low, Short, Dining Height",
    ("seat_height", 'Counter 24"-27"'): "Counter Height",
    ("seat_height", 'Bar 28"-33"'): "Bar Height",
    ("seat_height", 'Extra Tall 34"-40"'): "Spectator Height, Extra Tall",
    ("seat_height", "Adjustable Height"): "Swivel Lift, Gas Lift, Pneumatic",

    # seat_material
    ("seat_material", "Polyester"): "Polyester Fabric, Poly",
    ("seat_material", "Cotton"): "100% Cotton, Cotton Blend",
    ("seat_material", "Linen"): "Linen Blend, Woven Linen",
    ("seat_material", "Chenille"): "Soft Chenille",
    ("seat_material", "Velvet"): "Performance Velvet, Plush Velvet",
    ("seat_material", "Boucle"): "Bouclé",
    ("seat_material", "Corduroy"): "Ribbed Corduroy",
    ("seat_material", "Microsuede"): "Microfiber, Faux Suede",
    ("seat_material", "Leather"): "Genuine Leather, Faux Leather",
    ("seat_material", "Mesh"): "Breathable Mesh",

    # seat_plushness
    ("seat_plushness", "Soft"): "Plush, Ultra Plush",
    ("seat_plushness", "Medium"): "Medium Firm, Balanced",
    ("seat_plushness", "Firm"): "Supportive, Extra Firm",

    # style
    ("style", "Modern"): "Sleek, Minimalist",
    ("style", "Contemporary"): "Modern Contemporary, Current",
    ("style", "Casual"): "Relaxed, Everyday",
    ("style", "Cottage"): "Shabby Chic, Country Cottage",
    ("style", "Country"): "Rustic Country, Americana",
    ("style", "Old World"): "European, Antique, Heritage",
    ("style", "Transitional"): "Classic Modern, Blended",
    ("style", "Traditional"): "Classic, Formal, Timeless",
    ("style", "Vintage"): "Retro, Antique, Distressed",
    ("style", "Industrial"): "Urban Industrial, Loft",
    ("style", "Mission"): "Arts & Crafts, Craftsman",
    ("style", "Mid Century"): "Mid-Century Modern, MCM, Mid Century Modern",
    ("style", "Craftsman"): "Mission, Arts and Crafts",
    ("style", "Tropical"): "Island, Resort",
    ("style", "Glam"): "Glamour, Hollywood Regency, Luxe",
    ("style", "Classic"): "Traditional, Timeless",
    ("style", "Scandinavian"): "Nordic, Scandi, Minimalist",
    ("style", "Chic"): "Stylish, Parisian",
    ("style", "French"): "French Country, Provincial",
    ("style", "Glamour"): "Glam, Luxe",
    ("style", "Farmhouse"): "Modern Farmhouse, Rustic Farmhouse",
    ("style", "Lodge/Cabin"): "Cabin, Lodge, Rustic",
    ("style", "Bohemian"): "Boho, Boho Chic",
    ("style", "Coastal"): "Beach, Seaside, Nautical",
    ("style", "Indoor/Outdoor"): "All-Weather, Patio",
    ("style", "Eclectic"): "Global, Mixed",
    ("style", "Retro"): "Vintage, 70s, Mid-Century",
    ("style", "Art Deco"): "Deco, Gatsby, Geometric",
    ("style", "Urban"): "City, Loft, Industrial",
    ("style", "Bling"): "Glam",
    ("style", "Nautical"): "Coastal, Maritime",
    ("style", "Southwest"): "Southwestern, Desert, Western",
    ("style", "Modern / Contemporary"): "Modern, Contemporary",
    ("style", "Country / Farmhouse"): "Country, Farmhouse",
    ("style", "Rustic / Southwestern"): "Rustic, Southwestern, Southwest",
    ("style", "Nautical & Coastal"): "Nautical, Coastal, Beach",
    ("style", "Cabin / Lodge"): "Cabin, Lodge, Rustic",

    # table_base_style
    ("table_base_style", "Double Pedestal"): "Twin Pedestal, Dual Pedestal",
    ("table_base_style", "Legs"): "Four Leg, 4-Leg",
    ("table_base_style", "Pedestal"): "Single Pedestal, Center Pedestal",
    ("table_base_style", "Storage"): "Storage Base, Shelf Base",
    ("table_base_style", "Trestle"): "Trestle Base, X-Base",

    # table_height
    ("table_height", 'Counter (34"-40")'): "Counter Height, Gathering Height",
    ("table_height", 'Bar (41"-43")'): "Bar Height, Pub Height",
    ("table_height", "Adjustable"): "Adjustable Height, Lift Top",
    ("table_height", 'Standard (28"-33")'): "Standard Height, Dining Height, Regular Height",
    ("table_height", 'Extra Tall (44"-47")'): "Extra Tall, Spectator Height",

    # table_top_shape (missing)
    ("table_top_shape", "Square"): "Square Top",
    ("table_top_shape", "Round"): "Circular, Round Top",
    ("table_top_shape", "Oval"): "Elliptical, Racetrack",
    ("table_top_shape", "Triangular"): "Triangle",
    ("table_top_shape", "Hexagonal"): "Hexagon, 6-Sided",
    ("table_top_shape", "Octagonal"): "Octagon, 8-Sided",
    ("table_top_shape", "Rectangular"): "Rectangle, Oblong",
    ("table_top_shape", "Triangle"): "Triangular",
    ("table_top_shape", "Free Form"): "Live Edge, Organic, Irregular",
    ("table_top_shape", "Hexagon"): "Hexagonal, 6-Sided",

    # upholstery_material
    ("upholstery_material", "Boucle"): "Bouclé, Teddy",
    ("upholstery_material", "Fabric"): "Cloth, Textile, Woven",
    ("upholstery_material", "Faux Leather"): "PU Leather, Vegan Leather, Leatherette, Vinyl",
    ("upholstery_material", "Synthetic Fabric"): "Polyester, Microfiber, Nylon",
    ("upholstery_material", "Chenille"): "Soft Chenille",
    ("upholstery_material", "Corduroy"): "Ribbed Corduroy",
    ("upholstery_material", "Cotton"): "100% Cotton, Cotton Blend",
    ("upholstery_material", "Denim"): "Chambray, Jean",
    ("upholstery_material", "Fleece"): "Sherpa",
    ("upholstery_material", "Faux Fur"): "Fake Fur, Shearling",
    ("upholstery_material", "Genuine Leather"): "Real Leather, Top Grain Leather, Full Grain Leather",
    ("upholstery_material", "Leather"): "Top Grain Leather, Real Leather",
    ("upholstery_material", "Linen"): "Linen Blend, Flax",
    ("upholstery_material", "Mesh"): "Breathable Mesh",
    ("upholstery_material", "Microfiber / Microsuede"): "Microfiber, Microsuede, Suede",
    ("upholstery_material", "Performance Fabric"): "Stain Resistant Fabric, Crypton, Revolution",
    ("upholstery_material", "Polyester"): "Polyester Blend, Poly",
    ("upholstery_material", "Polyrattan"): "PE Rattan, Resin Wicker",
    ("upholstery_material", "Recycled Materials"): "Eco-Friendly",
    ("upholstery_material", "Suede"): "Faux Suede, Microsuede",
    ("upholstery_material", "Velvet"): "Performance Velvet, Crushed Velvet",
    ("upholstery_material", "Vinyl"): "PVC, Faux Leather",
    ("upholstery_material", "Wicker / Rattan"): "Wicker, Rattan",
    ("upholstery_material", "Wool"): "Wool Blend",
    ("upholstery_material", "Solid Fabric"): "Plain Fabric",
    ("upholstery_material", "Woven Fabric"): "Textured Weave",
    ("upholstery_material", "Full Grain Leather"): "Aniline Leather, Genuine Leather",

    # virtual_style
    ("virtual_style", "Cabin / Lodge"): "Cabin, Lodge, Rustic",
    ("virtual_style", "Cottage / Country"): "Cottage, Country, Shabby Chic",
    ("virtual_style", "French Country"): "French Provincial, French",
    ("virtual_style", "Glam"): "Glamour, Hollywood Regency, Luxe",
    ("virtual_style", "Industrial"): "Urban Industrial, Loft",
    ("virtual_style", "Mid - Century Modern"): "Mid-Century Modern, MCM, Mid Century",
    ("virtual_style", "Modern"): "Sleek, Minimalist",
    ("virtual_style", "Modern / Contemporary"): "Modern, Contemporary",
    ("virtual_style", "Rustic"): "Farmhouse, Distressed, Reclaimed",
    ("virtual_style", "Scandinavian"): "Nordic, Scandi",
    ("virtual_style", "Traditional"): "Classic, Formal",
}


def dynamic_synonym(code: str, opt: str) -> str | None:
    if (code, opt) in SYN_MAP:
        return SYN_MAP[(code, opt)]
    if code == "number_of_blades" and opt.isdigit():
        return f"{opt}-Blade, {opt} Blade, {opt} Blades"
    if code == "piece_set" and opt.endswith(" Piece"):
        n = opt.split()[0]
        return f"{n}-Piece, {n}pc, {n} Pc"
    if code == "seating_capacity" and opt.startswith("Seats "):
        n = opt.split()[1]
        return f"{n}-Seater, {n} Seater"
    if code == "set_of":
        n = opt.replace("Set of ", "").strip()
        words = {"2": "Two", "3": "Three", "4": "Four", "5": "Five", "6": "Six", "7": "Seven", "8": "Eight", "9": "Nine", "12": "Twelve"}
        if n.isdigit():
            extra = f", Set of {words[n]}" if n in words else ""
            return f"Pack of {n}, {n}-Pack{extra}"
    if code == "mattress_thickness" and opt.endswith('"'):
        n = opt[:-1]
        return f"{n} Inch, {n}-Inch, {n} in"
    return None


def main() -> None:
    wb_in = load_workbook(XLSX_PATH, read_only=True, data_only=True)
    ws_in = wb_in["in"]
    rows_in = ws_in.iter_rows(values_only=True)
    next(rows_in)  # skip old header
    all_rows = list(rows_in)
    wb_in.close()

    wb_out = Workbook(write_only=True)
    ws_out = wb_out.create_sheet("in")
    ws_out.append(["ATTRIBUTE_ID", "ATTRIBUTE_CODE", "FRONTEND_LABEL", "OPTION", "SYNONYMS", "AI_ADDED_SYNONYMS"])

    added_count = 0
    kept_count = 0
    for r in all_rows:
        aid, code, label, opt = r[0], r[1], r[2], r[3]
        syn = r[4] if len(r) > 4 else None
        has_existing = syn is not None and str(syn).strip() != ""

        ai_flag = ""
        if not has_existing and code and opt is not None:
            new_syn = dynamic_synonym(str(code), str(opt))
            if new_syn:
                syn = new_syn
                ai_flag = "Yes"
                added_count += 1
        elif has_existing:
            kept_count += 1

        ws_out.append([aid, code, label, opt, syn, ai_flag])

    wb_out.save(XLSX_PATH)
    print(f"Saved {XLSX_PATH}: kept {kept_count} existing synonym rows, added {added_count} AI synonym rows (total {len(all_rows)} rows).")


if __name__ == "__main__":
    main()
