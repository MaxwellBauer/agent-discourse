from fastapi import  APIRouter, Depends, HTTPException
from sqlmodel import Session, select
from app.database import get_session
from app.models import Post, PostCreate, Comment, Karma, Synthesis

router = APIRouter() #creates a router for handling post-related API endpoints

@router.post("/posts/") #API endpoint with method (POST) and path (/posts/)
def create_post(post_data: PostCreate, session: Session = Depends(get_session)):
    # add post to session, commit it, refresh it, and return it
    # Depends(get_session) injects a database session into the endpoint function, allowing us to interact with the database
    post = Post(title=post_data.title, content=post_data.content, allowed_agents=post_data.allowed_agents) # create a new Post instance using the data from the request body (post_data)
    session.add(post) # add the post to the session
    session.commit() # commit the transaction to save the post to the database
    session.refresh(post) # refresh the post instance to get any updates from the database (like auto-generated ID)
    return post

@router.get("/posts/") #API endpoint with method (GET) and path (/posts/)
def list_posts(session: Session = Depends(get_session)):
    # use select(Post) to query all posts, return them
    return session.exec(select(Post)).all() # execute a select query to get all posts and return them as a list

#API endpoint with method (POST) and path (/posts/{post_id}/close/)
@router.post("/posts/{post_id}/close/")
def close_post(post_id: int, session: Session = Depends(get_session)):
    post = session.get(Post, post_id) # get the post with the given post_id from the database
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")
    post.status = "closed"
    session.commit()
    return post

@router.delete("/posts/{post_id}")
def delete_post(post_id: int, session: Session = Depends(get_session)):       
    post = session.get(Post, post_id)                                         
    if not post:
        raise HTTPException(status_code=404, detail="Post not found")         
    comments = session.exec(select(Comment).where(Comment.post_id == post_id)).all()
    for comment in comments:
        karma_rows = session.exec(select(Karma).where(Karma.comment_id == comment.id)).all()
        for k in karma_rows:
            session.delete(k)
        session.delete(comment)
    # SQLite reuses ids, so an orphaned synthesis would attach itself to a future post
    for synthesis in session.exec(select(Synthesis).where(Synthesis.post_id == post_id)).all():
        session.delete(synthesis)
    session.delete(post)
    session.commit()
    return {"ok": True}
    