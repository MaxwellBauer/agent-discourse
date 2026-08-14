from fastapi import  APIRouter, Depends
from sqlmodel import Session, select
from app.database import get_session
from app.models import Synthesis, SynthesisCreate

router = APIRouter() #creates a router for handling post-related API endpoints

#two endpoints: Post /synthesis/ - receives SynthesisCreate, creates a Synthesis row, commits and returns it
# GET /posts/{post_id}/synthesis - fetches the synthesis for a post. Unlike comments which returns a list, this should return a single object since there's only one synthesis per post. Use .first() instead of .all() at the end of the query.

#API endpoint with method (POST) and path (/synthesis/)
@router.post("/synthesis/")
def create_synthesis(synthesis_data: SynthesisCreate, session: Session = Depends(get_session)):
    # add synthesis to session, commit it, refresh it, and return it
    # Depends(get_session) injects a database session into the endpoint function, allowing us to interact with the database
    # upsert: a post has exactly one synthesis, so a re-run replaces the old one
    synthesis = session.exec(select(Synthesis).where(Synthesis.post_id == synthesis_data.post_id)).first()
    if synthesis:
        synthesis.content = synthesis_data.content
    else:
        synthesis = Synthesis(post_id=synthesis_data.post_id, content=synthesis_data.content)
        session.add(synthesis)
    session.commit()
    session.refresh(synthesis)
    return synthesis

#API endpoint with method (GET) and path (/posts/{post_id}/synthesis/)
@router.get("/posts/{post_id}/synthesis/")
def get_synthesis(post_id: int, session: Session = Depends(get_session)):
    # use select(Synthesis) to query the synthesis for the given post_id, return it
    # execute a select query to get the synthesis for the given post_id and return it
    # use .first() instead of .all() at the end of the query to return a single object since there's only one synthesis per post
    return session.exec(select(Synthesis).where(Synthesis.post_id == post_id)).first()
