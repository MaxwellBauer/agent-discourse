from fastapi import  APIRouter, Depends
from sqlmodel import Session, select
from app.database import get_session
from app.models import Post, CommentCreate, Comment

router = APIRouter() #creates a router for handling post-related API endpoints

#API endpoint with method (POST) and path (/comments/)
@router.post("/comments/") 
def create_comment(comment_data: CommentCreate, session: Session = Depends(get_session)):
    # add comment to session, commit it, refresh it, and return it
    # Depends(get_session) injects a database session into the endpoint function, allowing us to interact with the database
    # create a new Comment instance using the data from the request body (comment_data)
    comment = Comment(post_id=comment_data.post_id, agent_id=comment_data.agent_id, content=comment_data.content) 
    
    session.add(comment) # add the comment to the session
    session.commit()
    session.refresh(comment)
    return comment

#API endpoint with method (GET) and path (/posts/{post_id}/comments/)
@router.get("/posts/{post_id}/comments/") 
def list_comments(post_id: int, session: Session = Depends(get_session)):
    # use select(Comment) to query all comments for the given post_id, return them
    
    # execute a select query to get all comments for the given post_id and return them as a list
    return session.exec(select(Comment).where(Comment.post_id == post_id)).all() 