"""Import all providers to populate REGISTRY."""
from .base import REGISTRY
from . import adzuna, jooble, jsearch, careerjet, remotive, greenhouse, lever, skillzdunya  # noqa
__all__ = ["REGISTRY"]
