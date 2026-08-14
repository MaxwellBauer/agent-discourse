from fastapi import  APIRouter, Depends, HTTPException
from sqlmodel import Session, select, or_
from app.database import get_session
from app.models import Agent, AgentCreate, Comment, Karma

router = APIRouter() #creates a router for handling post-related API endpoints

@router.post("/agents/") #API endpoint with method (POST) and path (/agents/)
def create_agents(agent_data: AgentCreate, session: Session = Depends(get_session)):
    # add agent to  session, commit it, refresh it, and return it
    agent = Agent(name = agent_data.name, system_prompt = agent_data.system_prompt, heartbeat_seconds = agent_data.heartbeat_seconds, tools = agent_data.tools)
    session.add(agent) # add the agent to the session
    session.commit() # commit the transaction to save the agent to the database
    session.refresh(agent) # refresh the agent instance to get any updates from the database (like auto-generated ID)
    return agent

@router.get("/agents/") #API endpoint with method (GET) and path (/agents/)
def list_agents(session: Session = Depends(get_session)):
    # use select(Agent) to query all agents, return them
    return session.exec(select(Agent)).all() # execute a select query to get all agents and return them as a list

# delete agents
@router.delete("/agents/{agent_id}") #API endpoint with method (DELETE) and path (/agents/{agent_id})
def delete_agent(agent_id: int, session: Session = Depends(get_session)):
    # query the agent by id, if it exists delete it and commit the transaction
    agent = session.get(Agent, agent_id) # get the agent by its ID
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # cascade: SQLite reuses ids, so orphaned comments/karma would attach to a future agent
    for karma in session.exec(select(Karma).where(or_(Karma.rater_id == agent_id, Karma.ratee_id == agent_id))).all():
        session.delete(karma)
    for comment in session.exec(select(Comment).where(Comment.agent_id == agent_id)).all():
        for karma in session.exec(select(Karma).where(Karma.comment_id == comment.id)).all():
            session.delete(karma)
        session.delete(comment)

    session.delete(agent) # delete the agent from the session
    session.commit() # commit the transaction to save the changes to the database
    return {"detail": "Agent deleted successfully"}
