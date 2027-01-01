# SPDX-License-Identifier: MIT
"""Authenticated reads of the Library's regional defaults."""

from fastapi import APIRouter, Depends, HTTPException

from db.models import User
from deps import require_user
from services.library.defaults_pack.loader import UnknownTechnology
from services.library.regional_values import by_region

router = APIRouter()


# Keep decoded slashes out of the application shell fallback.
@router.get("/{technology:path}", include_in_schema=False)
@router.get("/{technology}")
def read_regions(technology: str, _user: User = Depends(require_user)):
    if len(technology) > 600 or "/" in technology:
        raise HTTPException(404, "Technology not found.")
    try:
        return by_region(technology)
    except UnknownTechnology:
        raise HTTPException(404, "Technology not found.") from None
