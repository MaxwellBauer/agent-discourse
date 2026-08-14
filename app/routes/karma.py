from fastapi import  APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from app.database import get_session
from app.models import RatingCreate, Karma

router = APIRouter() #creates a router for handling post-related API endpoints

#API endpoint with method (POST) and path (/karma/)
@router.post("/karma/") 
def create_rating(rating_data: RatingCreate, session: Session = Depends(get_session)):
    # add rating to comment, commit it, refresh it, and return it
    # Depends(get_session) injects a database session into the endpoint function, allowing us to interact with the database
    # create a new rating instance using the data from the request body (comment_data)
    rating = Karma(comment_id=rating_data.comment_id, rater_id=rating_data.rater_id, ratee_id=rating_data.ratee_id, score=rating_data.score)
    
    session.add(rating) # add the rating to the session
    try:
        session.commit()
    except IntegrityError:
        # UNIQUE(comment_id, rater_id): each agent may only rate a comment once
        session.rollback()
        raise HTTPException(status_code=409, detail="This agent has already rated this comment")
    session.refresh(rating)
    return rating

#API endpoint with method (GET) and path (/comments/{comment_id}/karma/)
@router.get("/comments/{comment_id}/karma/") 
def get_comment_karma(comment_id: int, session: Session = Depends(get_session)):
    # use select(Karma) to get all Karma rows of comment, then sum

    ratings = session.exec(select(Karma).where(Karma.comment_id == comment_id)).all()
    return {"comment_id": comment_id, "score": sum(r.score for r in ratings)}