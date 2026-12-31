from fastapi import APIRouter, Depends

from services.auth import Principal, current_principal
from services.auth.permissions import permissions

router = APIRouter(prefix="/system/auth", tags=["system"])


@router.get("/me")
def me(p: Principal = Depends(current_principal)) -> dict:
    return {"workspace_id": p.workspace_id, "user_id": p.user_id, "role": p.role, "audiences": list(p.audiences), "read_only": p.read_only, "permissions": sorted(permissions(p))}
