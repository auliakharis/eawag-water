"""Category registry. To add a category, create a module defining CATEGORY and list it here."""

from . import drinking_water

CATEGORIES = {m.CATEGORY.name: m.CATEGORY for m in (drinking_water,)}
