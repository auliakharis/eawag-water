import pandas as pd
import matplotlib.pyplot as plt

df = pd.read_csv(
    "data/raw/wpdx/wpdx_plus_kenya_sample.csv",
    low_memory=False,
)

counts = df["water_source_category"].fillna(
    "Missing"
).value_counts()

ax = counts.plot(kind="bar", figsize=(9, 5))

ax.set_title("WPdx+ — Water Source Categories (1,000-Row Sample)")
ax.set_xlabel("Water Source Category")
ax.set_ylabel("Number of Records")

plt.xticks(rotation=35, ha="right")
plt.tight_layout()
plt.savefig("wpdx/exploratory/wpdx/exploratory/outputs/wpdx_source_categories.png", dpi=200)