"""The Profile sections with an editor, a module each, named for the section's id in profile.STEPS.

Each module registers its drafter with @steps.drafter and what it adds to the page's data with @steps.view_part, so a
new section is a new file here and changes no line another section's branch also changes. Every module in this folder
is loaded, as the server loads every script in static/profile.
"""
import importlib
import pkgutil

for _found in sorted(pkgutil.iter_modules(__path__), key=lambda module: module.name):
    importlib.import_module(f"{__name__}.{_found.name}")
