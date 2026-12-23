"""Opt-in local demonstration credentials. Never run as part of deployment."""

from sqlalchemy import select

from app.auth import create
from app.config import settings
from app.database import Session, engine
from app.models import User
from app.schemas import Personal

from .seed import seed

if __name__ == "__main__":
    if settings.app_env != "local" or engine.url.host not in {"localhost", "127.0.0.1"}:
        raise SystemExit("Demo credentials are restricted to a local database.")
    seed()
    email = "demo@example.com"
    with Session() as db:
        if not db.scalar(select(User).where(User.email == email)):
            create(
                Personal(name="Asha", city="Bengaluru", diet="veg", allergens=["peanut"]),
                email,
                "TwiggyLocal!42",
            )
    print("Local demo account ready")
