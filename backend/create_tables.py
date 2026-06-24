"""One-off helper for creating database tables from ORM metadata."""

from app.database.session import engine
from app.database.base import Base

from app.voice.models import CallLog
from app.voice.models import Expense

# Importing the models registers their tables on Base.metadata, which create_all
# then materializes in the configured database.
Base.metadata.create_all(bind=engine)

print("Tables created successfully")
