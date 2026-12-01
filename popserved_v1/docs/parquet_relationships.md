# Parquet relationships

Deliverable tables (`deliverables/population_served_100m/`) and how they join. The 1 km package (`deliverables/population_served/`) has the same shape.

```mermaid
erDiagram
    osm_world_drinking_water ||--|| osm_feature_population : "feature_id"
    geo_units ||--o{ geo_units : "unit_id = parent_unit_id"
    geo_units ||--o{ population_served : "unit_id"
    geo_units ||--o{ osm_feature_population : "unit_id = adm1_unit_id / adm2_unit_id"
    water_points_2024 }o--o| osm_world_drinking_water : "osm_id ~ feature_id"
    network_infrastructure }o--o| osm_world_drinking_water : "osm_id ~ feature_id"

    osm_world_drinking_water {
        string feature_id PK
        string feature_type
        string jmp_class
        string country
        bool included
        geometry geometry
    }
    osm_feature_population {
        string feature_id PK,FK
        string iso3
        string adm1_unit_id FK
        string adm2_unit_id FK
        float population_served
        string confidence
    }
    geo_units {
        string unit_id PK
        string geo_level
        string iso3
        string parent_unit_id FK
        float population
        geometry geometry
    }
    population_served {
        string unit_id FK
        string geo_level
        int year
        string area
        string service
        string indicator
        float pct
        float population
    }
    water_points_2024 {
        string point_id PK
        string wpdx_id
        string osm_id
        float population_served
    }
    network_infrastructure {
        string osm_id PK
        string infra_type
    }
```

| Table | Rows | Grain | Use it for |
|---|---|---|---|
| `osm_world_drinking_water` (root) | 2.88 M | one OSM water feature | Feature catalogue: type, JMP/WHO class, location, include/exclude reason |
| `osm_feature_population` | 2.88 M | one OSM feature | Population served per feature, with admin unit and confidence |
| `geo_units` | 52 k | country / ADM1 / ADM2 | Names, boundaries, population, region groupings; parent-child hierarchy |
| `population_served` | 1.92 M | unit × year × area × service × indicator | JMP-style coverage (% and people) per admin unit |
| `reference_tables/country_population` | 5.9 k | country × year | Population 2000–2024 (237 UN entities); joins `geo_units.unit_id` on `iso3` |
| `reference_tables/jmp_extract` | 721 k | one JMP value (see `record_type`) | Everything read from the JMP files; see the folder's README |
| `kenya_v2/water_points_2024` | 29 k | one Kenya water point (WPdx + OSM) | Kenya-only point-level estimate |
| `kenya_v2/network_infrastructure` | 2.6 k | one OSM network asset | Kenya pipes/tanks/treatment context |

## Typical joins

| Question | Join |
|---|---|
| Feature details + people served | `osm_world_drinking_water` ⋈ `osm_feature_population` on `feature_id` |
| Sum feature population by district | `osm_feature_population.adm2_unit_id` → `geo_units.unit_id` |
| Coverage map | `population_served` ⋈ `geo_units` on `unit_id` (filter `geo_level`, `year`, `indicator`) |
| Roll ADM2 up to ADM1 / country | `geo_units.parent_unit_id` → `geo_units.unit_id` |
| Kenya OSM points vs v1 | `water_points_2024.osm_id` ↔ `feature_id` (check ID prefix format first) |

`osm_points_admin_units.parquet` (1 km package only) is just `feature_id → adm1/adm2_unit_id`, already folded into `osm_feature_population`.
