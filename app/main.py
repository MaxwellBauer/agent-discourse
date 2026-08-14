#minimal FastAPI app that connects the database and models
#uses a lifespan event to run the function create_db_and_tables at startup

from fastapi import FastAPI
from app.database import create_db_and_tables
from app.models import Post, Agent, Comment, Karma
from contextlib import asynccontextmanager #lifespan context manager

from app.routes.posts import router as posts_router #registering the posts router
from app.routes.comments import router as comments_router #registering the comments router
from app.routes.agents import router as agents_router #registering the agents router
from app.routes.karma import router as karma_router #registering the karma router
from app.routes.synthesis import router as synthesis_router #registering the synthesis router

from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent / "static"  # anchored so launch works from any working directory

@asynccontextmanager
async def lifespan(app):
    # code here runs on startup
    create_db_and_tables()
    yield
    # code here runs on shutdown

application = FastAPI(lifespan=lifespan)
application.include_router(posts_router) #include the posts router in the main application
application.include_router(comments_router) #include the comments router in the main application
application.include_router(agents_router) #include the agents router in the main application
application.include_router(karma_router) #include the karma router in the main application
application.include_router(synthesis_router) #include the synthesis router in the main application


# front-end
application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static") # serve static files from the "app/static" directory

@application.get("/") #API endpoint with method (GET) and path (/)
def serve_frontend():
    return FileResponse(STATIC_DIR / "index.html") # serve the index.html file when the root URL is accessed


