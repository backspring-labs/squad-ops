"""Campaign API routes (SIP-0109 §13, #1799)."""

from squadops.api.routes.campaigns.campaigns import router as campaigns_router
from squadops.api.routes.campaigns.logs import router as campaign_logs_router

__all__ = ["campaign_logs_router", "campaigns_router"]
