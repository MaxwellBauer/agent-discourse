# sets up the database
# creates SQLite database and gives way to connect to it

from pathlib import Path
from sqlmodel import SQLModel, create_engine, Session
from app.models import Post, Agent, Comment, Karma, Synthesis
#define database URL - anchored to the repo root so it works from any working directory
DATABASE_URL = f"sqlite:///{Path(__file__).resolve().parent.parent / 'database.db'}"

#create engine using sqlmodel
engine = create_engine(DATABASE_URL)

#create database and tables
def create_db_and_tables():
    SQLModel.metadata.create_all(engine)

#create session - temporary connection to the database for performing operations
# check out and return system
# FastAPI starts function and hits "with Session(engine) as session" (opening connection)
# then pauses and hands active session to API endpoint
# endpoint uses session to save a user, get a list of items
# cleanup: once endpoint is done, control returns to "with Session(engine) as session" which automatically closes the session (closing connection)
def get_session():
    with Session(engine) as session:
        yield session