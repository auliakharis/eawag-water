"""popserved: harmonised definitions and estimates of population served by WASH services.

Modules
-------
vocab       Harmonised vocabularies (JMP source/facility types, service ladders, WHO system templates).
classify    Household-level classification of survey responses (JMP core questions) into service ladders.
jmp_rules   Re-implementation of the JMP interpolation / extrapolation / extension rules.
served      Country-level population served by service level (top-down, from JMP + UN population).
aggregate   Regional and global aggregation with JMP-style imputation and coverage thresholds.
systems     System-level (utility / water point) population-served estimation and reconciliation.
spatial     Gridded-population (WorldPop) zonal statistics for service areas and water points.
"""

__version__ = "0.1.0"
