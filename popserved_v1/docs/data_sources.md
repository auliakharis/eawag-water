# Data sources

All inputs are public. `popserved download` and the scripts fetch them into `data/raw/`, which is not
committed. URLs are kept in `src/popserved/sources.py`.

| Source | Publisher | Used for | Licence / terms |
|---|---|---|---|
| JMP household estimates 2000–2024: world, regions and country files (release 2025) | WHO/UNICEF JMP, washdata.org | Country shares, population, survey data points, label classifications | Free use with attribution |
| JMP core questions for household surveys (2018) | WHO/UNICEF JMP | Response codes, monitoring definitions | © UNICEF/WHO (cited, not redistributed) |
| JMP methodology: 2017 update & SDG baselines | WHO/UNICEF JMP | Estimation and aggregation rules | © UNICEF/WHO |
| JMP inequalities files (sub-national, wealth) | WHO/UNICEF JMP | Sub-national survey patterns | Free use with attribution |
| Compendium of drinking-water systems and technologies (2025) | WHO | System templates, technology sheets, capacities | CC BY-NC-SA 3.0 IGO |
| World Population Prospects 2024 / World Urbanization Prospects 2018 (via JMP files) | UN DESA | Population denominators | UN terms |
| World Population Prospects 2024, total population (direct CSV) | UN DESA | `country_population.parquet`: complete country series 2000–2024 | CC BY 3.0 IGO |
| Database on Household Size and Composition 2026 | UN DESA Population Division | Persons per connection | CC BY 3.0 IGO |
| M49 standard country codes | UN Statistics Division | Master regions for imputation, ISO mapping | UN terms |
| WorldPop Global2 R2025A, constrained, 100 m, 2015–2030 | WorldPop, University of Southampton (doi:10.5258/SOTON/WP00839) | Gridded population | CC BY 4.0 |
| geoBoundaries gbOpen (Kenya ADM1: RCMRD, public domain; ADM2: IEBC/OCHA, CC BY 3.0 IGO) | William & Mary geoLab | Admin units | Per boundary, recorded in outputs |
| DHS Program API (sub-national indicators `WS_SRCE_P_*`, `WS_TLET_P_*`) | ICF / USAID DHS Program | Sub-national patterns and validation | DHS terms of use |
| Water Point Data Exchange Plus (WPdx+) | WPdx | Water-point inventory and benchmark | CC BY 4.0 |
| World Bank WDI (SP.POP.TOTL) | World Bank | Alternative denominators (not used by default) | CC BY 4.0 |
| Sphere Handbook 2018 | Sphere Association | Users per tap, handpump and open well | Cited |
| world-atlas 2.0 (Natural Earth 1:110m) | Natural Earth / M. Bostock | Explorer world map | Public domain / ISC |
