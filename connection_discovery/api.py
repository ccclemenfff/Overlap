"""Internal router for a trusted backend. The response contains private audit data."""
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import DiscoveryRequest, DiscoveryResult, discover

router = APIRouter()


@router.post("/internal/discovery/v1/evaluate", response_model=DiscoveryResult)
def evaluate(request: DiscoveryRequest) -> DiscoveryResult:
    return discover(request)


app = FastAPI(title="Overlap internal connection discovery")
app.include_router(router)


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid discovery snapshot"})
