from datetime import date,datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter,HTTPException
from app.providers.kbs_provider import index_history,validate_request
from app.core.provider_errors import upstream_reason,upstream_status
from app.core.serialization import utc_now_iso

router=APIRouter()

@router.get("/indices/{symbol}/ohlcv",tags=["kbs-index"])
def indices(symbol:str,start:date,end:date):
    if end>datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).date():
        raise HTTPException(400,"Future index end date")
    try:validate_request(symbol.upper(),start,end)
    except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    try:
        result=index_history(symbol.upper(),start,end)
        result["retrieved_at"]=utc_now_iso()
        return result
    except Exception as exc:
        raise HTTPException(upstream_status(exc),detail={"message":"KBS index source unavailable",
            "provider":"kbs","provider_error":upstream_reason(exc)}) from exc
