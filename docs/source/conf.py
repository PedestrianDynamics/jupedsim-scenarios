# Sphinx configuration for jupedsim-scenarios.
# Style and stack mirror the main jupedsim docs:
# sphinx-book-theme + sphinx-autoapi + myst-nb.

import datetime
import shutil
from pathlib import Path

import jupedsim_scenarios

# ---------------------------------------------------------------------------
# Project information
# ---------------------------------------------------------------------------

project = "jupedsim-scenarios"
author = "The JuPedSim Development Team"
copyright = (
    f"{datetime.datetime.today().year}, Forschungszentrum Jülich GmbH, IAS-7"
)

version = getattr(jupedsim_scenarios, "__version__", "")
release = version

# ---------------------------------------------------------------------------
# Mirror the bottleneck tutorial notebook into source/notebooks/.
# Single source of truth lives at ../../examples/bottleneck_tutorial.ipynb.
# ---------------------------------------------------------------------------

_HERE = Path(__file__).parent
_EXAMPLE_NB = _HERE.parent.parent / "examples" / "bottleneck_tutorial.ipynb"
_NB_DEST = _HERE / "notebooks" / "bottleneck_tutorial.ipynb"
if not _EXAMPLE_NB.exists():
    raise FileNotFoundError(
        f"Tutorial notebook not found at {_EXAMPLE_NB}. "
        "The docs build expects examples/bottleneck_tutorial.ipynb to exist; "
        "regenerate it with `python examples/_build_notebook.py`."
    )
_NB_DEST.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(_EXAMPLE_NB, _NB_DEST)

# Mirror the focused how-to notebooks into source/notebooks/howtos/.
# Single source of truth lives at ../../examples/howtos/*.ipynb.
_HOWTO_SRC = _HERE.parent.parent / "examples" / "howtos"
_HOWTO_DEST = _HERE / "notebooks" / "howtos"
_HOWTO_DEST.mkdir(parents=True, exist_ok=True)
for _nb in sorted(_HOWTO_SRC.glob("*.ipynb")):
    shutil.copy2(_nb, _HOWTO_DEST / _nb.name)

# Mirror example assets so notebooks' `../assets/...` references resolve
# identically when run raw and when rendered into the docs.
_ASSET_SRC = _HERE.parent.parent / "examples" / "assets"
_ASSET_DEST = _HERE / "notebooks" / "assets"
_ASSET_DEST.mkdir(parents=True, exist_ok=True)
for _asset in _ASSET_SRC.iterdir():
    _dest = _ASSET_DEST / _asset.name
    if _asset.is_file():
        shutil.copy2(_asset, _dest)
    elif _asset.is_dir():
        if _dest.exists():
            shutil.rmtree(_dest)
        shutil.copytree(_asset, _dest)

# Mirror cookbook notebooks + their scenario_files/ into the docs tree.
# Source of truth lives at ../../examples/cookbook/.
_COOKBOOK_SRC = _HERE.parent.parent / "examples" / "cookbook"
_COOKBOOK_DEST = _HERE / "notebooks" / "cookbook"
_COOKBOOK_DEST.mkdir(parents=True, exist_ok=True)
for _nb in sorted(_COOKBOOK_SRC.glob("*.ipynb")):
    shutil.copy2(_nb, _COOKBOOK_DEST / _nb.name)
_COOKBOOK_FILES_SRC = _COOKBOOK_SRC / "scenario_files"
_COOKBOOK_FILES_DEST = _COOKBOOK_DEST / "scenario_files"
if _COOKBOOK_FILES_DEST.exists():
    shutil.rmtree(_COOKBOOK_FILES_DEST)
shutil.copytree(_COOKBOOK_FILES_SRC, _COOKBOOK_FILES_DEST)

# Publish the JSON Schema at its $id, <site>/schemas/scenario/v3.json.
# Single source of truth is the file the package ships.
_SCHEMA_SRC = _HERE.parent.parent / "src" / "jupedsim_scenarios" / "schema" / "scenario-v3.json"
_SCHEMA_SITE = _HERE / "_schema_site"
_SCHEMA_DEST = _SCHEMA_SITE / "schemas" / "scenario" / "v3.json"
_SCHEMA_DEST.parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(_SCHEMA_SRC, _SCHEMA_DEST)

# ---------------------------------------------------------------------------
# General configuration
# ---------------------------------------------------------------------------

extensions = [
    "sphinx.ext.mathjax",
    "sphinx.ext.viewcode",
    "sphinx.ext.intersphinx",
    "sphinx.ext.napoleon",
    "sphinx_copybutton",
    "sphinx_favicon",
    "notfound.extension",
    "autoapi.extension",
    "myst_nb",
]

templates_path: list[str] = []
exclude_patterns: list[str] = []

# Cross-project linking — match jupedsim's intersphinx targets so symbols
# resolve when we reference jupedsim / shapely / pedpy types.
intersphinx_mapping = {
    "python": ("https://docs.python.org/3/", None),
    "shapely": ("https://shapely.readthedocs.io/en/stable/", None),
    "jupedsim": ("https://www.jupedsim.org/stable/", None),
    "pedpy": ("https://pedpy.readthedocs.io/stable/", None),
}

# ---------------------------------------------------------------------------
# autoapi — static API reference generated from the source tree.
# ---------------------------------------------------------------------------

autoapi_dirs = ["../../src/jupedsim_scenarios"]
autoapi_root = "api"
autoapi_options = [
    "members",
    "undoc-members",
    "show-inheritance",
    "show-module-summary",
    "imported-members",
]
autoapi_ignore = [
    "**/tests/**",
]
autoapi_add_toctree_entry = False
autoapi_python_class_content = "class"
autoapi_member_order = "groupwise"

add_module_names = False




# ---------------------------------------------------------------------------
# myst-nb — render Jupyter notebooks as docs pages.
#   "force" re-executes every notebook on every docs build so the
#   published outputs always reflect the current jupedsim-scenarios
#   package, not whatever state the notebooks happened to be committed
#   in. Trade-off: docs builds take longer and require the full
#   simulation runtime (declared in docs/requirements.txt). Sweep
#   notebooks can run for a few minutes; the timeout is raised
#   accordingly.
# ---------------------------------------------------------------------------

nb_execution_mode = "force"
nb_execution_timeout = 1800
nb_execution_raise_on_error = True
myst_enable_extensions = [
    "amsmath",
    "colon_fence",
    "deflist",
    "dollarmath",
    "html_image",
]

# ---------------------------------------------------------------------------
# HTML output — sphinx-book-theme, same chrome as jupedsim.org.
# ---------------------------------------------------------------------------

html_theme = "sphinx_book_theme"
html_static_path = ["_static"]
html_extra_path = ["_schema_site"]
html_css_files = ["css/custom.css"]
html_logo = "_static/jupedsim.svg"
html_context = {"default_mode": "light"}

html_theme_options = {
    "home_page_in_toc": False,
    "use_fullscreen_button": False,
    "use_issues_button": False,
    "use_download_button": False,
    "article_header_end": ["search-button", "toggle-secondary-sidebar"],
    "show_toc_level": 2,
    "icon_links": [
        {
            "name": "GitHub",
            "url": "https://github.com/PedestrianDynamics/jupedsim-scenarios",
            "icon": "fa-brands fa-github",
        },
        {
            "name": "PyPI",
            "url": "https://pypi.org/project/jupedsim-scenarios/",
            "icon": "https://img.shields.io/pypi/v/jupedsim-scenarios",
            "type": "url",
        },
    ],
}

html_sidebars = {
    "**": ["navbar-logo", "icon-links", "search-field", "sbt-sidebar-nav.html"]
}
