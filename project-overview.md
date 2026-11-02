# Building a Global Geospatial Database for Drinking Water Infrastructure

| | |
|---|---|
| **Project ID** | 2 |
| **Challenge Giver** | Dr Karin Gallandat, Eawag |
| **Contact** | karin.gallandat@eawag.ch |
| **Academic Coach** | Valentina Boeva |

---

## 1. Project Overview

| | |
|---|---|
| **Context** | At least 2.2 billion people lack access to safe drinking water globally. The data needed to understand where infrastructure exists and to prioritize improvements is fragmented across multiple platforms, formats and geographies. |
| **Aim** | Support infrastructure planning, climate risk analysis, public health applications, and monitoring of progress toward universal access to safe drinking water. |
| **Goal** | Create an interactive, global geospatial database for drinking water infrastructure. |
| **Tools** | Geographic Information Systems (GIS); code to be adapted for extracting features from different databases (e.g., Nirandjan et al., 2022); other tools. |
| **Focus** | Major open-access datasets (e.g., OpenStreetMap, mWater). |
| **Support** | Eawag provides water-sector expertise and collaborates with the International Institute for Applied Systems Analysis (IIASA), Austria (Dr Linda See). |

---

## 2. Dataset & Challenge

### Data Sources

Three global, open-source databases (plus relevant regional/national datasets, tbc):

| Source | Link | Size / Content |
|---|---|---|
| **OpenStreetMap (OSM)** | <https://planet.openstreetmap.org/> | As of 2021: 14k+ water towers, 12k+ tanks, 7k+ treatment plants, … |
| **mWater Data Portal** | <https://portal.mwater.co/#/> | 1M+ geolocated water points or sources, based on survey data |
| **Water Point Data Exchange (WPdx)** | <https://www.waterpointdata.org/> | 800k+ entries for water points or sources |

**Content:** lists with GPS coordinates and water point characteristics (mWater, WPdx) or geospatial objects (OSM), with some potential overlap between databases.

> This challenge is an opportunity to work with real-world, messy, large-scale geospatial datasets and turn them into something coherent and policy-relevant.

### Challenge Components

1. **Extract & combine** — identify and extract all relevant features from the selected databases and combine them into a single database.
2. **Harmonize** — align terminology, data types and geometries to make comparisons possible.
3. **Estimate population served** — using available data or a WorldPop layer.
4. *(If time permits)* **Interactive tool** — develop a tool for exploration and decision-making support.

---

## 3. Evaluation & Success Criteria

### Evaluation Metrics

- Documentation of the data harmonization, aggregation and cleaning process
- Reliability of served-population estimates (and/or documentation of uncertainties)
- Mapping and/or descriptive statistics of drinking water infrastructure access
- *If applicable:* user-friendliness and clarity of the interactive database/platform

### A Successful Project…

- Creates a new global, harmonized geospatial intelligence layer for drinking water infrastructure
- Estimates populations served by different types of drinking water infrastructure
- Develops an interactive platform that can potentially support infrastructure planning, climate risk analyses, public health applications, …
- Has potential for open-source contribution and academic publication

---

## 4. Additional Resources

### Reference Material

| Resource | Notes |
|---|---|
| [JMP service ladder for SDG 6](https://washdata.org/sites/default/files/documents/reports/2019-03/JMP-2018-core-questions-for-household-surveys.pdf) | Defines drinking water service levels for Sustainable Development Goal 6, including how different source types are categorised. Very much at the user level. |
| [JMP country files](https://washdata.org/data/downloads) | Estimates of the proportion of people using different levels of drinking water services. Could serve as a cross-check, or as a "default" value when other databases have no information. |
| [WHO compendium of water systems](https://www.who.int/publications/i/item/9789240113992) | Too detailed overall, but **page 5 of the PDF** gives a sense of the different elements found in a drinking water system. Could help (re)categorise elements from the different databases. |

### National & Regional Databases

> Not all of these have been checked in detail. Global databases take priority.

| Region | Database | Notes |
|---|---|---|
| **USA** | [SDWIS](https://www.epa.gov/ground-water-and-drinking-water/safe-drinking-water-information-system-sdwis-federal-reporting) | Basic system information |
| **USA** | [Community water system service area boundaries](https://www.epa.gov/ground-water-and-drinking-water/community-water-system-service-area-boundaries) | System boundaries |
| **Nepal** | [NWASH](https://nwash.gov.np/) | |
| **France** | [Eaufrance services](https://www.services.eaufrance.fr/pro/telechargement#donnees-services) | |
| **Latin America** | [IDB observatory (OLAS)](https://www.olasdata.org/visualizations) | |
| **EU** | [Eurostat water statistics](https://ec.europa.eu/eurostat/databrowser/explore/all/envir?lang=en&subtheme=env.env_wat.env_nwat&display=list&sort=category&extractionId=env_wat_cat) | |

---

## 5. Candidate Sources for Geolocation & Ground Truth

> Team suggestions, not from the challenge giver. Check the licence and coverage of each source before using it.

### Other Geolocated Water Databases

| Database | What it contains | Possible use |
|---|---|---|
| [Global Dam Watch](https://www.globaldamwatch.org/) (GRanD, GOODD, GeoDAR) | Dams and reservoirs worldwide, as points and polygons | Reservoirs and other large raw-water sources |
| [HydroLAKES](https://www.hydrosheds.org/products/hydrolakes) | Polygons of about 1.4M lakes and reservoirs | Context for surface-water sources |
| [HydroWASTE](https://www.hydrosheds.org/products/hydrowaste) | About 58k wastewater treatment plants, with the population each serves | A reference for how served population can be estimated; risk of mixing it up with drinking water treatment plants |
| [Overture Maps](https://overturemaps.org/) (base / infrastructure theme) | Cleaned, versioned infrastructure features, largely taken from OSM | An easier way to get OSM water features than parsing the planet file |
| Nirandjan et al. (2022), *Scientific Data* | Global Critical Infrastructure Spatial Index, including water infrastructure taken from OSM | Extraction code and tag lists to reuse (already listed under Tools) |
| [IGRAC GGIS](https://ggis.un-igrac.org/) | Global groundwater monitoring wells and aquifer data | Context for groundwater sources and boreholes |

### Imagery for Ground Truth

**Street-level and photo sources** (good for checking point features such as water towers, taps and kiosks):

| Source | Notes |
|---|---|
| Photos attached to **WPdx / mWater** records | Many water-point surveys include a photo link, giving the most direct ground truth |
| [Mapillary](https://www.mapillary.com/developer) | Open, crowd-sourced street-level imagery with an API to query by location; coverage varies a lot |
| [KartaView](https://kartaview.org/) | Open street-level imagery, similar to Mapillary |
| [Wikimedia Commons](https://commons.wikimedia.org/) | Geotagged photos of water towers, treatment plants, etc. |

**Aerial and satellite imagery** (good for larger features such as treatment plants, reservoirs and tanks):

| Source | Resolution | Coverage |
|---|---|---|
| [Sentinel-2](https://dataspace.copernicus.eu/) | 10 m | Global, free; enough for reservoirs and large plants only |
| [SWISSIMAGE](https://www.swisstopo.admin.ch/en/orthoimage-swissimage-10) | 10 cm | Switzerland, open data |
| [NAIP](https://planetarycomputer.microsoft.com/dataset/naip) | ~0.6–1 m | USA; can be paired with the SDWIS service-area boundaries |
| [OpenAerialMap](https://openaerialmap.org/) | Varies (often drone imagery) | Patchy, but sometimes covers low-income regions |

**Labelled computer-vision datasets** with a "storage tank" class, such as [xView](http://xviewdataset.org/) and [DOTA](https://captain-whu.github.io/DOTA/). These are mostly oil and industrial tanks, so they are useful for pre-training only, not as water ground truth.

### Population Layers (to cross-check WorldPop)

- [GHSL](https://human-settlement.emergency.copernicus.eu/): built-up area and population grids
- [Meta High Resolution Population Density Maps](https://dataforgood.facebook.com/dfg/tools/high-resolution-population-density-maps)
- [Google Open Buildings](https://sites.research.google/open-buildings/): building footprints for Africa, Asia and Latin America

### How These Could Serve as Ground Truth

1. Take a stratified random sample of features from the merged database, stratified by source, feature type and region.
2. For each feature, pull the nearest street-level photo or an aerial tile.
3. Label each feature by hand (exists / wrong type / not found) to estimate precision for each source.
4. Use the regions with dense coverage (Switzerland, the USA, Nepal) to estimate how much the global databases miss (recall).