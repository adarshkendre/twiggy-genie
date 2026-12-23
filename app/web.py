from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates

from .config import settings
from .schemas import CENTERS

routes = APIRouter()
templates = Jinja2Templates(directory="templates")


@routes.get("/", include_in_schema=False)
@routes.get("/login", include_in_schema=False)
@routes.get("/signup", include_in_schema=False)
def home(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"cities": list(CENTERS), "mode": settings.agent_mode, "page": request.url.path},
    )
