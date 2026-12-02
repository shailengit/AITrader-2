"""Edge research: deterministic review and residual attribution."""
from app.services.edge.residual import residual_edge
from app.services.edge.reviewer import CRITERIA, review

__all__ = ["CRITERIA", "residual_edge", "review"]
