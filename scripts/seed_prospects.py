#!/usr/bin/env python3
"""Seed the MISSION 001 Dubai real-estate discovery pool (100 companies).

Company names, RERA/activity context and source pages come from public
directories fetched on 2026-12-26 (see data/prospects/discovery-sources.md).
Website domains are resolved by fetching candidate public homepages and
checking that the page title/content matches the brand and mentions Dubai/UAE.
Unresolved websites stay blank; nothing is guessed into the CRM.

Examples:
    python scripts/seed_prospects.py --resolve
    python scripts/seed_prospects.py --resolve --only "Dacha Real Estate"
"""
from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import requests  # noqa: E402

from common import (  # noqa: E402
    CRM_SCHEMA_PATH,
    PROSPECTS_DIR,
    ensure_dir,
    load_config,
    log_action,
    now_iso,
    read_json,
    today,
    write_csv,
    write_json,
)

USER_AGENT = "Mozilla/5.0 (compatible; BUILDICY-ONEBOX-Research/1.0; +https://buildicy.com)"

D_DIR = "https://www.dubairealestatedirectory.com/"
D_GUIDE = "https://www.dubairealestatedirectory.com/best-real-estate-agencies-dubai"
TB_ALL = "https://top-real-estate-brokers.com/best-agencies-in-dubai"
TB_RENT = "https://top-real-estate-brokers.com/best-agency-for-rentals-dubai"
TB_LUX = "https://top-real-estate-brokers.com/best-agency-for-luxury-property-dubai"
TB_MAR = "https://top-real-estate-brokers.com/best-agencies/dubai-marina"
BF_ALL = "https://www.brokeragefinder.ae/brokerages"
PS_AG = "https://www.propsearch.ae/dubai-real-estate-agents"

SOURCES = {
    "dubai_real_estate_directory": D_DIR,
    "dubai_real_estate_directory_guide": D_GUIDE,
    "top_brokers_all": TB_ALL,
    "top_brokers_rentals": TB_RENT,
    "top_brokers_luxury": TB_LUX,
    "top_brokers_marina": TB_MAR,
    "brokeragefinder": BF_ALL,
    "propsearch_agents": PS_AG,
}

REAL_ESTATE_AGENCY = "real estate agency"
BOUTIQUE = "boutique property brokerage"
INDEPENDENT = "independent real estate firm"
LUXURY = "luxury property agency"
PROPERTY_MGMT = "property management company"

SEEDS: list[tuple[str, str, str, str, str, str]] = [
    ("fäm Properties", REAL_ESTATE_AGENCY, "Business Bay", "famproperties.com", f"{D_GUIDE};{D_DIR};{TB_ALL}", "Est. 2009 per directory; 662 agents / 1,688 deals per TopBrokers (26 Dec 2026)"),
    ("haus & haus", REAL_ESTATE_AGENCY, "Gold & Diamond Park", "www.hausandhaus.com", f"{D_GUIDE};{D_DIR};{TB_ALL}", "Est. 2013 per directory; RERA 12357; 1,058 deals per TopBrokers (26 Dec 2026)"),
    ("White & Co Real Estate", REAL_ESTATE_AGENCY, "Business Bay", "whiteandcogroup.com", f"{TB_ALL};{TB_RENT};{TB_MAR}", "RERA 25663; 2,028 deals / 510 agents per TopBrokers (26 Dec 2026)"),
    ("Allsopp & Allsopp", REAL_ESTATE_AGENCY, "Dubai Marina", "www.allsoppandallsopp.com", f"{D_GUIDE};{D_DIR};{TB_ALL}", "Est. 2008 per directory; RERA 1815; 987 deals per TopBrokers (26 Dec 2026)"),
    ("Driven Properties", REAL_ESTATE_AGENCY, "Business Bay", "www.drivenproperties.com", f"{D_GUIDE};{D_DIR};{TB_ALL}", "Est. 2012 per directory; RERA 11917; 963 deals per TopBrokers (26 Dec 2026)"),
    ("Metropolitan Premium Properties", REAL_ESTATE_AGENCY, "Business Bay", "metropolitan.re", f"{D_GUIDE};{D_DIR};{TB_ALL}", "Est. 2008 per directory; RERA 11899; 740 deals per TopBrokers (26 Dec 2026)"),
    ("Harbor Real Estate", REAL_ESTATE_AGENCY, "Al Satwa", "", TB_ALL, "RERA 2004; 582 deals / 381 agents per TopBrokers (26 Dec 2026)"),
    ("Homes 4 Life Real Estate LLC", REAL_ESTATE_AGENCY, "Jumeirah Village Circle", "homes4life.ae", f"{TB_ALL};{TB_RENT};{PS_AG}", "RERA 1760; 535 deals per TopBrokers (26 Dec 2026)"),
    ("Luxfolio Real Estate Brokers LLC", REAL_ESTATE_AGENCY, "Business Bay", "luxfoliorealestate.ae", f"{TB_ALL};{TB_RENT}", "RERA 23275; 495 deals per TopBrokers (26 Dec 2026)"),
    ("McCone Properties", REAL_ESTATE_AGENCY, "Jumeirah Village Circle", "www.mcconeproperties.com", f"{D_GUIDE};{D_DIR};{TB_ALL};{PS_AG}", "Est. 2014 per directory; RERA 12065; 478 deals per TopBrokers (26 Dec 2026)"),
    ("Huspy Dubai", REAL_ESTATE_AGENCY, "Dubai Marina", "www.huspy.com", f"{TB_ALL};{TB_RENT}", "RERA 19498; 470 deals per TopBrokers (26 Dec 2026)"),
    ("Aeon & Trisl Real Estate Brokers", REAL_ESTATE_AGENCY, "Dubai Hills Estate", "aeonandtrisl.com", f"{D_GUIDE};{D_DIR};{TB_ALL}", "Est. 2013 per directory; RERA 2461; 445 deals per TopBrokers (26 Dec 2026)"),
    ("Tabani Real Estate LLC", REAL_ESTATE_AGENCY, "Arjan", "", TB_ALL, "RERA 283; 432 deals per TopBrokers (26 Dec 2026)"),
    ("Provident Real Estate", REAL_ESTATE_AGENCY, "Business Bay", "providentestate.com", f"{D_GUIDE};{D_DIR};{TB_ALL}", "Est. 2008 per directory; RERA 1933; 421 deals per TopBrokers (26 Dec 2026)"),
    ("Classic Properties Real Estate", REAL_ESTATE_AGENCY, "Business Bay", "", TB_ALL, "RERA 18715; 419 deals per TopBrokers (26 Dec 2026)"),
    ("AVENEW REAL ESTATE BROKER LLC", REAL_ESTATE_AGENCY, "Dubai Islands", "", TB_ALL, "RERA 25665; 396 deals per TopBrokers (26 Dec 2026)"),
    ("On Plan Real Estate", REAL_ESTATE_AGENCY, "Arjan", "", TB_ALL, "RERA 23173; 392 deals per TopBrokers (26 Dec 2026)"),
    ("Dacha Real Estate", REAL_ESTATE_AGENCY, "Dubai Marina", "", f"{TB_ALL};{TB_RENT};{PS_AG}", "RERA 393; 390 deals per TopBrokers (26 Dec 2026); founded 2004 per Propsearch"),
    ("Allegiance Real Estate", REAL_ESTATE_AGENCY, "Al Hebiah Third", "", TB_ALL, "RERA 23405; 381 deals per TopBrokers (26 Dec 2026)"),
    ("Union Square House Real Estate", REAL_ESTATE_AGENCY, "Business Bay", "", f"{TB_ALL};{TB_LUX}", "RERA 2443; 362 deals per TopBrokers (26 Dec 2026)"),
    ("Betterhomes", REAL_ESTATE_AGENCY, "", "betterhomes.ae", f"{D_GUIDE};{D_DIR}", "Est. 1986 per directory (one of Dubai's oldest agencies)"),
    ("AX Capital", REAL_ESTATE_AGENCY, "", "axcapital.ae", f"{D_GUIDE};{D_DIR}", "Est. 2018 per directory"),
    ("Espace Real Estate", REAL_ESTATE_AGENCY, "", "espace.ae", f"{D_GUIDE};{D_DIR}", "Est. 2009 per directory"),
    ("D&B Properties", REAL_ESTATE_AGENCY, "", "", D_DIR, "Est. 2015 per directory"),
    ("Exclusive Links Real Estate Brokers", BOUTIQUE, "Dubai Production City", "exclusivelinks.ae", f"{D_GUIDE};{D_DIR};{PS_AG}", "Est. 2005 per directory; RERA 708 per Propsearch"),
    ("Xperience Realty", REAL_ESTATE_AGENCY, "", "", D_DIR, "Est. 2020 per directory"),
    ("Engel & Völkers Dubai", LUXURY, "Dubai Marina", "www.engelvoelkers.com/en-ae/dubai/", f"{D_GUIDE};{D_DIR};{TB_RENT}", "International franchise; RERA 16081; 346 deals per TopBrokers (26 Dec 2026)"),
    ("Knight Frank UAE", LUXURY, "", "www.knightfrank.ae", f"{D_GUIDE};{D_DIR}", "International property consultancy"),
    ("Savills Dubai", LUXURY, "Palm Jumeirah", "www.savills.ae", f"{D_GUIDE};{D_DIR};{TB_LUX};{TB_RENT}", "International brand; RERA 422; 164 deals per TopBrokers (26 Dec 2026)"),
    ("Bluechip Real Estate", BOUTIQUE, "", "", D_DIR, "Est. 2005 per directory"),
    ("Profound Properties", REAL_ESTATE_AGENCY, "Business Bay", "", D_DIR, "Est. 2020 per directory"),
    ("Think Realty", REAL_ESTATE_AGENCY, "", "", D_DIR, "Listed in Dubai Real Estate Directory"),
    ("Unique Properties", REAL_ESTATE_AGENCY, "Downtown Dubai", "", f"{D_DIR};{TB_LUX}", "Est. 2008 per directory; RERA 1085; 145 deals per TopBrokers (26 Dec 2026)"),
    ("Coldwell Banker UAE", REAL_ESTATE_AGENCY, "", "coldwellbanker.ae", D_DIR, "International franchise"),
    ("Asyan Properties", REAL_ESTATE_AGENCY, "", "", D_DIR, "Listed in Dubai Real Estate Directory"),
    ("Rcapital Real Estate", PROPERTY_MGMT, "", "", D_DIR, "Property management specialist per directory listing"),
    ("Octa Properties", REAL_ESTATE_AGENCY, "", "octaproperties.com", TB_ALL, "Named in TopBrokers agent ranking (Mohammad Fawaz Sous, BRN 49671)"),
    ("OBG Real Estate Broker", REAL_ESTATE_AGENCY, "Dubai Marina", "", TB_LUX, "RERA 17196; 122 deals per TopBrokers (26 Dec 2026)"),
    ("H&S Real Estate", REAL_ESTATE_AGENCY, "Jumeirah Village Circle", "", TB_LUX, "RERA 12207; 122 deals per TopBrokers (26 Dec 2026)"),
    ("Alarfeen Real Estate", REAL_ESTATE_AGENCY, "", "", TB_RENT, "RERA 29081; 4,055 rental listings (#1 rentals per TopBrokers, 26 Dec 2026)"),
    ("M R ONE PROPERTIES L.L.C", LUXURY, "", "", TB_LUX, "RERA 36780; #1 luxury avg deal AED 10.7M per TopBrokers (26 Dec 2026)"),
    ("Banke International Properties", REAL_ESTATE_AGENCY, "Business Bay", "", TB_RENT, "RERA 12108; 819 rental listings per TopBrokers (26 Dec 2026)"),
    ("K D K REAL ESTATE L.L.C", REAL_ESTATE_AGENCY, "Jumeirah Village Circle", "", TB_RENT, "RERA 35247; 1,958 rental listings per TopBrokers (26 Dec 2026)"),
    ("HIGHWAY REAL ESTATE", REAL_ESTATE_AGENCY, "Al Jaddaf", "", TB_RENT, "RERA 29435; 1,642 rental listings per TopBrokers (26 Dec 2026)"),
    ("Xsite Real Estate Broker", REAL_ESTATE_AGENCY, "Jumeirah Village Circle", "", TB_RENT, "RERA 30804; 1,156 rental listings per TopBrokers (26 Dec 2026)"),
    ("HOUSE & HEDGES REAL ESTATE", REAL_ESTATE_AGENCY, "Jumeirah Village Circle", "", TB_RENT, "RERA 34322; 1,065 rental listings per TopBrokers (26 Dec 2026)"),
    ("Dream Oshan Properties", REAL_ESTATE_AGENCY, "Al Jaddaf", "", TB_RENT, "RERA 31330; 732 rental listings per TopBrokers (26 Dec 2026)"),
    ("BENCO REAL ESTATE L.L.C", LUXURY, "", "", TB_LUX, "RERA 26505; avg deal AED 8.4M per TopBrokers (26 Dec 2026)"),
    ("Wealth Key Real Estate", LUXURY, "Business Bay", "", TB_LUX, "RERA 31239; avg deal AED 7.7M per TopBrokers (26 Dec 2026)"),
    ("Christie's International Real Estate Dubai", LUXURY, "Business Bay", "", f"{TB_LUX};{PS_AG}", "RERA 11814; avg deal AED 7.6M per TopBrokers (26 Dec 2026)"),
    ("ARABIAN ACRES REAL ESTATE L.L.C", LUXURY, "Discovery Gardens", "", TB_LUX, "RERA 11638; avg deal AED 7.5M per TopBrokers (26 Dec 2026)"),
    ("Alcenza Properties LLC", LUXURY, "Business Bay", "", TB_LUX, "RERA 45630; avg deal AED 6.3M per TopBrokers (26 Dec 2026)"),
    ("House Hunters Real Estate", LUXURY, "Arabian Ranches 3", "", TB_LUX, "RERA 294; avg deal AED 5.9M per TopBrokers (26 Dec 2026)"),
    ("Desea Global Properties LLC", LUXURY, "Downtown Dubai", "", TB_LUX, "RERA 23654; avg deal AED 5.8M per TopBrokers (26 Dec 2026)"),
    ("Cogent Real Estate", LUXURY, "Business Bay", "", TB_LUX, "RERA 21126; avg deal AED 5.7M per TopBrokers (26 Dec 2026)"),
    ("EQUITY REAL ESTATES L.L.C", LUXURY, "Downtown Dubai", "", TB_LUX, "RERA 43321; avg deal AED 5.1M per TopBrokers (26 Dec 2026)"),
    ("Strada", REAL_ESTATE_AGENCY, "Dubai Hills Estate", "", TB_MAR, "RERA 29346; 357 deals per TopBrokers (26 Dec 2026)"),
    ("DDA Real Estate", REAL_ESTATE_AGENCY, "Business Bay", "", f"{TB_MAR};{PS_AG}", "RERA 31111; 288 deals per TopBrokers (26 Dec 2026)"),
    ("Paragon Properties", BOUTIQUE, "Dubai Sports City", "paragonproperties.ae", f"{BF_ALL};{PS_AG}", "Branches in Dubai & Ras Al Khaimah; RERA 28857"),
    ("Prosper Real Estate", BOUTIQUE, "Dubai Media City", "", BF_ALL, "Listed on BrokerageFinder (Dubai Media City)"),
    ("Gold Mark Real Estate", BOUTIQUE, "Motor City", "", BF_ALL, "Listed on BrokerageFinder (Motor City)"),
    ("Brown & Ferguson", BOUTIQUE, "Sobha Hartland", "", BF_ALL, "Listed on BrokerageFinder (Sobha Hartland)"),
    ("Osus Properties", BOUTIQUE, "Business Bay", "", BF_ALL, "Listed on BrokerageFinder (Business Bay)"),
    ("Maison Eight", BOUTIQUE, "Marina Plaza", "", BF_ALL, "Listed on BrokerageFinder (Marina Plaza)"),
    ("Vivid Living", BOUTIQUE, "Barsha Heights", "", BF_ALL, "Listed on BrokerageFinder (Barsha Heights)"),
    ("YHU Properties", BOUTIQUE, "Motor City", "", BF_ALL, "Listed on BrokerageFinder (Motor City)"),
    ("House of Orange", BOUTIQUE, "Business Bay", "", BF_ALL, "Listed on BrokerageFinder (Business Bay)"),
    ("BlackOak Real Estate", BOUTIQUE, "Marina Plaza", "", BF_ALL, "Listed on BrokerageFinder (Marina Plaza)"),
    ("XO Property", BOUTIQUE, "Motor City", "", BF_ALL, "Listed on BrokerageFinder (Motor City)"),
    ("Treo Homes", BOUTIQUE, "Studio City", "treohomes.com", f"{BF_ALL};{TB_LUX}", "RERA 19898; 234 deals per TopBrokers (26 Dec 2026)"),
    ("The Urban Nest", BOUTIQUE, "Barsha Heights", "", BF_ALL, "Listed on BrokerageFinder (Barsha Heights)"),
    ("LIVSTATE", BOUTIQUE, "Dubai Marina", "", BF_ALL, "Listed on BrokerageFinder (Dubai Marina)"),
    ("Mavrix Luxury Properties", LUXURY, "Business Bay", "", BF_ALL, "Listed on BrokerageFinder (Business Bay)"),
    ("Apex Homes", BOUTIQUE, "Barsha Heights", "", BF_ALL, "Listed on BrokerageFinder (Barsha Heights)"),
    ("BlackBrick.", LUXURY, "Dubai Sports City", "", f"{BF_ALL};{TB_LUX}", "RERA 26387; 54 deals; avg deal AED 7.8M per TopBrokers (26 Dec 2026)"),
    ("Casabella Luxury Real Estate", LUXURY, "Sheikh Zayed Road", "", BF_ALL, "Listed on BrokerageFinder (Sheikh Zayed Road)"),
    ("HMJ Equity", BOUTIQUE, "Business Bay", "", BF_ALL, "Listed on BrokerageFinder (Business Bay)"),
    ("Tier One", BOUTIQUE, "DIFC", "", BF_ALL, "Listed on BrokerageFinder (DIFC & Abu Dhabi)"),
    ("Primal Alliance", BOUTIQUE, "Jumeirah 3", "", BF_ALL, "Listed on BrokerageFinder (Jumeirah 3)"),
    ("Seven Century Real Estate", BOUTIQUE, "Business Bay", "", BF_ALL, "Listed on BrokerageFinder (Business Bay)"),
    ("EVOKE Luxury Living", LUXURY, "Downtown Dubai", "", BF_ALL, "Listed on BrokerageFinder (Burj Area, Downtown Dubai)"),
    ("LIV Squared Properties", BOUTIQUE, "Business Bay", "", BF_ALL, "Listed on BrokerageFinder (Business Bay)"),
    ("Rosenheim Luxury Properties", LUXURY, "The Greens", "", BF_ALL, "Listed on BrokerageFinder (The Greens)"),
    ("Apricity", BOUTIQUE, "Marina Plaza", "", BF_ALL, "Listed on BrokerageFinder (Marina Plaza)"),
    ("Edwards & Towers", BOUTIQUE, "Palm Jumeirah", "", BF_ALL, "Listed on BrokerageFinder (Palm Jumeirah & JGE)"),
    ("Agency Eight", BOUTIQUE, "Dubai Marina", "", BF_ALL, "Listed on BrokerageFinder (Marina, Dubai)"),
    ("Eleven & Co", BOUTIQUE, "Dubai", "", BF_ALL, "Listed on BrokerageFinder (Dubai & Abu Dhabi)"),
    ("Savoir Privé Properties", LUXURY, "The Greens", "", BF_ALL, "Listed on BrokerageFinder (Emaar Business Park, The Greens)"),
    ("Nuvello Real Estate", BOUTIQUE, "Dubai Investment Park", "", BF_ALL, "Listed on BrokerageFinder (Dubai Investment Park)"),
    ("DG Capital", BOUTIQUE, "Business Bay", "", BF_ALL, "Listed on BrokerageFinder (Ubora Tower, Business Bay)"),
    ("Gi Properties", BOUTIQUE, "Al Barsha 1", "", BF_ALL, "Listed on BrokerageFinder (Al Barsha 1, SZR)"),
    ("Croswell", BOUTIQUE, "Dubai Production City", "", BF_ALL, "Listed on BrokerageFinder (Dubai Production City)"),
    ("ERE Homes", BOUTIQUE, "The Greens", "", BF_ALL, "Listed on BrokerageFinder (The Greens)"),
    ("Nebo Skreb Real Estate", BOUTIQUE, "Jumeirah 3", "", BF_ALL, "Listed on BrokerageFinder (Jumeirah 3)"),
    ("Footprint Real Estate", BOUTIQUE, "", "fpproperty.com", "https://www.fpproperty.com", "Website identified during earlier discovery; public contact on site to be confirmed by audit"),
    ("Davies Realty", BOUTIQUE, "", "", PS_AG, "RERA ORN 41044; DED licence 1314365; founded by James Davies per Propsearch"),
    ("Aston Premium Real Estate", BOUTIQUE, "", "", PS_AG, "RERA ORN 44671 per Propsearch"),
    ("Daytona Properties", BOUTIQUE, "", "", PS_AG, "RERA ORN 30119; active since 2017 per Propsearch"),
    ("Faith Homes Real Estate", BOUTIQUE, "", "", PS_AG, "RERA ORN 29605 per Propsearch"),
    ("TSR Real Estate", BOUTIQUE, "", "", PS_AG, "RERA ORN 15996 per Propsearch"),
]

MANUAL_CANDIDATES: dict[str, list[str]] = {
    "Harbor Real Estate": ["https://harborrealestate.ae", "https://harbor-realestate.com", "https://harbor.ae", "https://harborrealestate.com", "https://harborproperties.ae"],
    "D&B Properties": ["https://dnbproperties.com", "https://dbproperties.ae", "https://dandbproperties.com", "https://dnbproperties.ae", "https://dandbproperties.ae", "https://dbproperties.com"],
    "Dacha Real Estate": ["https://dacharealestate.com", "https://dacharealestate.ae", "https://dacha.ae", "https://dacha.com"],
    "Alarfeen Real Estate": ["https://alarfeen.ae", "https://alarfeen.com", "https://alarfeenrealestate.com"],
    "M R ONE PROPERTIES L.L.C": ["https://mrone.ae", "https://mroneproperties.com", "https://mroneproperties.ae", "https://mrone.com"],
    "H&S Real Estate": ["https://hsrealestate.ae", "https://hsrealestate.com", "https://h-s.ae", "https://hsproperties.ae"],
    "OBG Real Estate Broker": ["https://obgrealestate.com", "https://obg.ae", "https://obgrealestate.ae", "https://obgproperties.com"],
    "Union Square House Real Estate": ["https://ush.ae", "https://unionsquarehouse.com", "https://unionsquarehouse.ae", "https://unionsquareproperties.com"],
    "Xsite Real Estate Broker": ["https://xsite.ae", "https://xsiterealestate.com", "https://xsite.com"],
    "Tier One": ["https://tierone.ae", "https://tieroneproperties.com", "https://tierone.com", "https://tier1.ae"],
    "House of Orange": ["https://houseoforange.ae", "https://houseoforange.com", "https://houseoforange.ae"],
    "XO Property": ["https://xoproperty.ae", "https://xoproperty.com", "https://xoprop.ae"],
    "DG Capital": ["https://dgcapital.ae", "https://dgcapital.com", "https://dg-capital.com"],
    "Agency Eight": ["https://agencyeight.ae", "https://agencyeight.com", "https://agency8.ae"],
    "Eleven & Co": ["https://elevenandco.ae", "https://elevenandco.com", "https://elevenco.ae", "https://eleven-co.com"],
    "BENCO REAL ESTATE L.L.C": ["https://benco.ae", "https://bencorealestate.com", "https://bencorealestate.ae", "https://benco.com"],
    "Wealth Key Real Estate": ["https://wealthkey.ae", "https://wealthkeyrealestate.com", "https://wealthkey.com"],
    "EQUITY REAL ESTATES L.L.C": ["https://equityrealestates.ae", "https://equityrealestates.com", "https://equity.ae"],
    "AVENEW REAL ESTATE BROKER LLC": ["https://avenew.ae", "https://avenew.com", "https://avenewrealestate.com"],
    "HIGHWAY REAL ESTATE": ["https://highwayrealestate.ae", "https://highwayrealestate.com", "https://highway.ae"],
    "Savoir Privé Properties": ["https://savoirprive.com", "https://savoirprive.ae", "https://savoirpriveproperties.com"],
    "Nebo Skreb Real Estate": ["https://neboskreb.com", "https://neboskreb.ae"],
    "Maison Eight": ["https://maisoneight.ae", "https://maisoneight.com", "https://maison8.ae", "https://maisoneightproperties.com"],
    "Brown & Ferguson": ["https://brownandferguson.com", "https://brown-ferguson.com", "https://brownandferguson.ae"],
    "Christie's International Real Estate Dubai": ["https://www.christiesrealestatedubai.com", "https://christiesrealestatedubai.ae", "https://www.christiesrealestate.com/dubai"],
    "Strada": ["https://strada.ae", "https://stradaproperties.com", "https://stradarealestate.com", "https://strada.com"],
    "DDA Real Estate": ["https://dda.ae", "https://ddarealestate.com", "https://ddarealestate.ae"],
    "K D K REAL ESTATE L.L.C": ["https://kdk.ae", "https://kdkrealestate.com", "https://kdkrealestate.ae", "https://kdkproperties.ae"],
    "Gi Properties": ["https://giproperties.ae", "https://giproperties.com", "https://gi.ae"],
    "Think Realty": ["https://thinkrealty.ae", "https://thinkrealty.com"],
    "Asyan Properties": ["https://asyanproperties.com", "https://asyanproperties.ae", "https://asyan.ae"],
    "Rcapital Real Estate": ["https://rcapital.ae", "https://rcapitalrealestate.com", "https://rcapital.com"],
    "Xperience Realty": ["https://xperiencerealty.com", "https://xperiencerealty.ae", "https://xperience.ae"],
    "Bluechip Real Estate": ["https://bluechiprealestate.ae", "https://bluechip.ae", "https://bluechiprealestate.com", "https://bluechipproperties.ae"],
    "Profound Properties": ["https://profoundproperties.ae", "https://profoundproperties.com"],
    "Unique Properties": ["https://uniqueproperties.ae", "https://unique-properties.com", "https://uniqueproperties.com"],
    "Prosper Real Estate": ["https://prosperrealestate.ae", "https://prosperrealestate.com", "https://prosper.ae"],
    "Gold Mark Real Estate": ["https://goldmarkrealestate.com", "https://goldmark.ae", "https://goldmarkrealestate.ae", "https://goldmarkproperties.com"],
    "Osus Properties": ["https://osusproperties.com", "https://osus.ae", "https://osusproperties.ae"],
    "Vivid Living": ["https://vividliving.ae", "https://vividliving.com", "https://vividlivingdubai.com"],
    "YHU Properties": ["https://yhuproperties.com", "https://yhu.ae", "https://yhuproperties.ae"],
    "BlackOak Real Estate": ["https://blackoakrealestate.com", "https://blackoak.ae", "https://blackoakrealestate.ae", "https://blackoakproperties.com"],
    "Apex Homes": ["https://apexhomes.ae", "https://apexhomesdubai.com", "https://apexhomes.com"],
    "BlackBrick.": ["https://blackbrick.ae", "https://blackbrick.com", "https://blackbrickproperties.com"],
    "Casabella Luxury Real Estate": ["https://casabellaluxury.com", "https://casabella.ae", "https://casabellaluxuryrealestate.com", "https://casabellaproperties.ae"],
    "HMJ Equity": ["https://hmjequity.com", "https://hmjequity.ae", "https://hmj.ae"],
    "Primal Alliance": ["https://primalalliance.com", "https://primalalliance.ae"],
    "Seven Century Real Estate": ["https://sevencentury.ae", "https://sevencenturyrealestate.com", "https://sevencentury.com"],
    "EVOKE Luxury Living": ["https://evokeluxuryliving.com", "https://evoke.ae", "https://evokeluxuryliving.ae"],
    "Rosenheim Luxury Properties": ["https://rosenheim.ae", "https://rosenheimproperties.com", "https://rosenheimluxuryproperties.com", "https://rosenheim.com"],
    "Apricity": ["https://apricity.ae", "https://apricity.com", "https://apricityproperties.com"],
    "Nuvello Real Estate": ["https://nuvello.ae", "https://nuvello.com", "https://nuvellorealestate.com"],
    "Croswell": ["https://croswell.ae", "https://croswell.com", "https://croswellproperties.com"],
    "ERE Homes": ["https://erehomes.com", "https://erehomes.ae", "https://ere.ae"],
    "House Hunters Real Estate": ["https://househunters.ae", "https://househuntersdubai.com", "https://househuntersrealestate.com"],
    "Dream Oshan Properties": ["https://dreamoshan.com", "https://dreamoshanproperties.com", "https://dreamoshan.ae"],
    "Desea Global Properties LLC": ["https://deseaglobal.com", "https://deseaglobalproperties.com", "https://desea.ae"],
    "Cogent Real Estate": ["https://cogentrealestate.ae", "https://cogent.ae", "https://cogentrealestate.com"],
    "Alcenza Properties LLC": ["https://alcenza.com", "https://alcenza.ae", "https://alcenzaproperties.com"],
    "ARABIAN ACRES REAL ESTATE L.L.C": ["https://arabianacres.ae", "https://arabianacresrealestate.com", "https://arabianacres.com"],
    "On Plan Real Estate": ["https://onplan.ae", "https://onplanrealestate.com", "https://onplanrealestate.ae"],
    "Allegiance Real Estate": ["https://allegiance.ae", "https://allegiancerealestate.com", "https://allegiancerealestate.ae"],
    "Classic Properties Real Estate": ["https://classicproperties.ae", "https://classicpropertiesrealestate.com", "https://classicproperties.com"],
    "Tabani Real Estate LLC": ["https://tabanirealestate.com", "https://tabani.ae", "https://tabanirealestate.ae"],
    "Banke International Properties": ["https://banke.ae", "https://bankeinternational.com", "https://bankeinternationalproperties.com", "https://bankeproperties.com"],
    "Davies Realty": ["https://daviesrealty.ae", "https://daviesrealty.com"],
    "Aston Premium Real Estate": ["https://astonpremiumrealestate.com", "https://astonpearl.com", "https://astonpearlrealestate.com", "https://astonpremium.ae"],
    "Daytona Properties": ["https://daytonaproperties.ae", "https://daytonaproperties.com"],
    "Faith Homes Real Estate": ["https://faithhomes.ae", "https://faithhomesrealestate.com", "https://faithhomesrealestate.ae"],
    "TSR Real Estate": ["https://tsrrealestate.com", "https://tsrrealestate.ae", "https://tsr.ae"],
}

MANUAL_OVERRIDES: dict[str, str] = {
    "Driven Properties": "https://www.drivenproperties.com",
    "Betterhomes": "https://www.bhomes.com/en",
    "Metropolitan Premium Properties": "https://metropolitan.realestate",
}

BAD_DOMAINS = {
    "tabanirealestate.com", "footprint.ae", "prosper.ae", "treorealestate.com",
    "astonpearl.com", "driven.ae", "betterhomes.ae", "metropolitan.re",
    "onplan.ae",
}

STOP = {
    "real", "estate", "estates", "properties", "property", "homes", "home", "group",
    "international", "llc", "limited", "ltd", "fzco", "fz", "broker", "brokers",
    "brokerage", "realty", "the", "and", "for", "co", "company", "global", "one",
}
GENERIC_TAILS = [
    ("real", "estate"), ("properties",), ("property",), ("realty",), ("estates",),
    ("estate",), ("group",), ("international",), ("dubai",), ("uae",), ("homes",),
]
PARKED = (
    "domain", "for sale", "parked", "godaddy", "hugedomains", "sedo", "namecheap",
    "dan.com", "afternic", "expired", "404", "not found", "coming soon",
    "under construction", "account suspended", "site unavailable", "default web site",
    "apache", "index of", "welcome to", "buy this",
)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def plain(name: str) -> tuple[list[str], str]:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    toks = re.findall(r"[a-z0-9]+", s)
    toks = [t for t in toks if t not in {"l", "c"} or len(toks) <= 3]
    toks = [t for t in toks if t not in {"llc", "ltd", "limited", "fzco", "fz"}]
    return toks, s


def brand_tokens(name: str) -> list[str]:
    toks, _ = plain(name)
    sig = [t for t in toks if len(t) >= 3 and t not in STOP]
    return sig or [t for t in toks if len(t) >= 1]


def candidates(name: str) -> list[str]:
    if name in MANUAL_CANDIDATES:
        out: list[str] = []
        for u in MANUAL_CANDIDATES[name]:
            if u not in out:
                out.append(u)
        return out
    toks, _ = plain(name)
    full = "".join(toks)
    b = list(toks)
    changed = True
    while changed and len(b) > 1:
        changed = False
        for seq in GENERIC_TAILS:
            if len(b) > len(seq) and tuple(b[-len(seq):]) == seq:
                b = b[:-len(seq)]
                changed = True
    brand = "".join(b)
    if len(brand) < 3:
        brand = full
    bases = [brand]
    if full != brand:
        bases.append(full)
    out = []
    for tld in ("ae", "com"):
        out.append(f"https://{brand}.{tld}")
    for suf in ("realestate", "properties"):
        for tld in ("ae", "com"):
            out.append(f"https://{brand}{suf}.{tld}")
    for base in bases[1:]:
        for tld in ("ae", "com"):
            out.append(f"https://{base}.{tld}")
    if "and" in toks:
        alt = "".join(t for t in toks if t != "and")
        for tld in ("ae", "com"):
            out.append(f"https://{alt}.{tld}")
    seen: list[str] = []
    for u in out:
        if u not in seen:
            seen.append(u)
    return seen[:12]


def verify(url: str, name: str) -> dict[str, Any] | None:
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=7, allow_redirects=True)
    except requests.exceptions.SSLError:
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=7, allow_redirects=True, verify=False)
        except Exception:
            return None
    except Exception:
        return None
    ctype = (resp.headers.get("content-type") or "").lower()
    if resp.status_code >= 400 or ("html" not in ctype and "xml" not in ctype):
        return None
    body = (resp.text or "")[:120000]
    low = body.lower()
    title_match = TITLE_RE.search(body)
    title = " ".join(title_match.group(1).split())[:160] if title_match else ""
    title_low = title.lower()
    desc_match = re.search(r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)', body, re.IGNORECASE)
    desc = (desc_match.group(1) if desc_match else "").lower()
    tokens = brand_tokens(name)
    dom = re.sub(r"^https?://(www\.)?", "", resp.url).split("/")[0].lower()
    title_brand = any(t in title_low for t in tokens)
    domain_brand = any(t in dom for t in tokens)
    real_estate_title = any(w in title_low for w in ("real estate", "property", "properties", "realty", "brokerage", "homes", "estates"))
    brand_hit = title_brand or (domain_brand and real_estate_title)
    geo_hit = any(w in title_low or w in desc for w in ("dubai", "uae", "united arab emirates")) or (
        dom.endswith(".ae") and real_estate_title
    )
    if not (brand_hit and geo_hit):
        return None
    if any(p in title_low for p in PARKED):
        return None
    return {"website": url.rstrip("/"), "final_url": resp.url, "title": title, "status": resp.status_code}


def resolve_one(name: str, hint: str, cache: dict[str, Any]) -> dict[str, Any]:
    tries: list[str] = []
    if hint:
        tries.append(hint if "://" in hint else "https://" + hint)
    for c in candidates(name):
        if c not in tries:
            tries.append(c)
    for url in tries[:12]:
        hit = verify(url, name)
        if hit:
            hit["method"] = "hint" if url.startswith(hint or "\0") else "generated_candidate"
            hit["resolved_at"] = now_iso()
            return hit
        time.sleep(0.1)
    return {"website": "", "method": "unresolved", "tries": tries[:12], "resolved_at": now_iso()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed Dubai real-estate prospects")
    parser.add_argument("--resolve", action="store_true", help="Resolve/fetch websites (public homepages)")
    parser.add_argument("--only", default="", help="Resolve only the named company")
    parser.add_argument("--reverify", action="store_true", help="Re-check cached websites with strict title/meta matching")
    args = parser.parse_args()

    ensure_dir(PROSPECTS_DIR)
    cache_path = PROSPECTS_DIR / "website-resolution.json"
    cache: dict[str, Any] = read_json(cache_path, default={}) or {}

    if args.reverify:
        for name, entry in list(cache.items()):
            site = entry.get("website") or ""
            dom = re.sub(r"^https?://(www\.)?", "", site).split("/")[0].lower()
            if name in MANUAL_OVERRIDES:
                site = MANUAL_OVERRIDES[name]
            elif dom in BAD_DOMAINS:
                site = ""
            if site:
                hit = verify(site, name)
                if hit:
                    hit["method"] = "reverified_strict"
                    hit["resolved_at"] = now_iso()
                    cache[name] = hit
                    continue
            cache[name] = {"website": "", "method": "reverify_failed", "previous": site, "resolved_at": now_iso()}
            print(f"REJECTED {name[:44]:44s} | {site}")
        write_json(cache_path, cache)
    schema = load_config("crm-schema.json")
    columns = schema["tabs"]["Prospects"]["columns"]

    now = now_iso()
    date = today()
    rows: list[dict[str, str]] = []
    resolved = 0
    unresolved = 0

    for idx, (name, segment, area, hint, srcs, notes) in enumerate(SEEDS, 1):
        if args.resolve and (not args.only or args.only == name):
            if name not in cache or not cache[name].get("website"):
                cache[name] = resolve_one(name, hint, cache)
                write_json(cache_path, cache)
                print(f"[{idx:3d}/{len(SEEDS)}] {name[:44]:44s} -> {cache[name].get('website') or 'UNRESOLVED'}")
        entry = cache.get(name, {})
        website = entry.get("website") or ""
        if website:
            resolved += 1
            ver = "website_verified"
            srcs_full = srcs + (";" + website if website not in srcs else "")
        else:
            unresolved += 1
            ver = "directory_listed"
            srcs_full = srcs
        rows.append({
            "prospect_id": f"OB-DXB-RE-{idx:04d}",
            "company_name": name,
            "country": "UAE",
            "city": "Dubai",
            "area": area,
            "industry": "Real Estate",
            "segment": segment,
            "website": website,
            "public_email": "",
            "email_source_url": "",
            "phone": "",
            "whatsapp": "",
            "linkedin_url": "",
            "instagram_url": "",
            "facebook_url": "",
            "x_url": "",
            "google_maps_url": "",
            "rating": "",
            "review_count": "",
            "source_urls": srcs_full,
            "research_date": date,
            "verification_status": ver,
            "icp_score": "",
            "digital_audit_status": "",
            "opportunity_summary": "",
            "stage": "discovered",
            "notes": notes,
            "created_at": now,
            "updated_at": now,
        })

    out_path = PROSPECTS_DIR / "prospects.csv"
    write_csv(out_path, rows, fieldnames=columns)

    md = [
        "# Discovery Sources — Dubai Real Estate (MISSION 001)",
        "",
        f"**Compiled:** {date}  ",
        f"**Target:** 100 real Dubai real-estate companies (agencies, boutique brokerages, luxury agencies, property management)  ",
        f"**Rows written:** {len(rows)} to `data/prospects/prospects.csv`  ",
        f"**Websites resolved & verified (homepage title/content match):** {resolved}  ",
        f"**Website unresolved (directory-listed only):** {unresolved}",
        "",
        "## Sources used",
        "",
        "| Key | URL | Accessed |",
        "|---|---|---|",
    ]
    for key, url in SOURCES.items():
        md.append(f"| {key} | {url} | {date} |")
    md += [
        "",
        "## Method",
        "",
        "- Company names, areas, RERA ORNs and deal/listing counts were read from the public directory pages above on "
        f"{date}. Deal counts and ORNs are directory-reported third-party data and are recorded as context in `notes`, not as independently verified facts.",
        "- Ratings/review counts from the directory were **not** copied into the CRM (left blank) so scoring stays conservative.",
        "- Website domains were resolved only by fetching public homepages and confirming the page title/content matches the brand and mentions Dubai/UAE "
        "(evidence cached in `data/prospects/website-resolution.json`). No email addresses were guessed; public emails are collected by `scripts/audit_site.py` from published pages only.",
        "- No LinkedIn scraping, no logins, no paywall/CAPTCHA bypass; rate-limited requests with a BUILDICY User-Agent.",
        "",
        "## Limits",
        "",
        "- Directory entries (deal counts, reviews, ORNs) may lag or contain errors; treat as discovery context until independently verified.",
        "- Unresolved websites must be found via human-reviewed web search or official registers before those rows can score well.",
        "- Scoring and outreach still require audits, email verification, suppression/eligibility checks and human campaign approval.",
        "",
    ]
    (PROSPECTS_DIR / "discovery-sources.md").write_text("\n".join(md), encoding="utf-8")
    log_action("seed_prospects.run", f"rows={len(rows)} resolved={resolved} unresolved={unresolved} resolve_flag={args.resolve}")
    print(f"Wrote {len(rows)} prospects to {out_path} (resolved={resolved}, unresolved={unresolved})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
