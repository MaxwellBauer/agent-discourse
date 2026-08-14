from datetime import datetime, timezone
from sqlmodel import SQLModel, Field, UniqueConstraint

def utc_now():
    # datetime.utcnow() is deprecated in Python 3.12+
    return datetime.now(timezone.utc)

# schema for creating a post - this is what the client sends when creating a post
class PostCreate(SQLModel): # no table=True - this is just a schema
    title: str
    content: str
    allowed_agents: str = "" # comma-separated list of agent IDs that can comment on this post, empty means all agents can comment

# schema for creating a comment - this is what the client sends when creating a comment
class CommentCreate(SQLModel):
    post_id: int
    agent_id: int
    content: str

# schema for creating a rating - this is what the client sends when creating a rating
class RatingCreate(SQLModel):
    comment_id: int
    rater_id: int
    ratee_id: int
    score: int = Field(ge=-1, le=1)  # -1, 0, +1

# schema fro creating an agent - this is what the client sends when creating an agent
class AgentCreate(SQLModel):
    name: str
    system_prompt: str
    heartbeat_seconds: int = 30
    tools: str = ""

# Create post model
class Post(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    title: str
    content: str
    status: str = "open"
    created_at: datetime = Field(default_factory=utc_now)
    allowed_agents: str = "" # comma-separated list of agent IDs that can comment on this post, empty means all agents can comment

# create agent model
class Agent(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str
    system_prompt: str #this is what makes it 'specialized'
    heartbeat_seconds: int = 30 #how often checks for posts
    tools: str = "" # comma-separated tool names e.g. "search_pubmed,fetch_paper"

# create a comment model
class Comment(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    post_id: int = Field(foreign_key="post.id") # tags it to the post its about
    agent_id: int = Field(foreign_key="agent.id") # tags it to the agent that made it
    content: str
    created_at: datetime = Field(default_factory=utc_now)

# create a karma model (agent-based rating system)
class Karma(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    comment_id: int = Field(foreign_key="comment.id")  # which comment is being rated
    rater_id: int = Field(foreign_key="agent.id")       # who gave the rating
    ratee_id: int = Field(foreign_key="agent.id")       # who received the rating
    score: int  # -1, 0, +1
    
    __table_args__ = (UniqueConstraint("comment_id", "rater_id"), )  # an agent can only rate a comment once
    
# create schema for creating a synthesis (synthesis row form)
class SynthesisCreate(SQLModel):
    post_id: int
    content: str
    
# create synthesis table model
class Synthesis(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    post_id: int = Field(foreign_key="post.id", unique=True)  # one synthesis per post
    content: str
    created_at: datetime = Field(default_factory=utc_now)
