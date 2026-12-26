"""Invented drop-off places, for tests that need any list and not the
private one."""

from functools import partial
from pathlib import Path

from src.infra.places.drop_off_sites import load_sites

EXAMPLE_SITES = Path(__file__).parent / "data" / "places.yaml"
load_example_sites = partial(load_sites, EXAMPLE_SITES)
