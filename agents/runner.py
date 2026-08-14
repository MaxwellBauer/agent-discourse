import anthropic
import os
import requests
import sys
from dotenv import load_dotenv
import time
import threading

from agents.tools import search_pubmed, search_wikipedia, search_arxiv, calculate, run_python

BASE_URL = os.getenv("AGENT_BLOG_URL", "http://localhost:8000")
REQUEST_TIMEOUT = 30  # seconds, for calls to our own API

declined_agents = {}  # post_id -> set of agent_ids that declined to contribute
finalizing_posts = set()  # post_ids currently being rated/synthesized/closed
declined_lock = threading.Lock()  # guards declined_agents and finalizing_posts

#chain lock from first heartbeat
active_chains = set() # post_ids currently being discussed
chain_lock = threading.Lock()

load_dotenv()
if not os.getenv("ANTHROPIC_API_KEY"):
    sys.exit("ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add your key.")
client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env


# thin wrappers around requests so every API call gets a timeout and surfaces HTTP errors
def api_get(path):
    resp = requests.get(f"{BASE_URL}{path}", timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    return resp.json()

def api_post(path, json=None):
    resp = requests.post(f"{BASE_URL}{path}", json=json, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    return resp

def response_text(response):
    # a response can contain multiple blocks (or none, if max_tokens truncated it)
    return "\n".join(b.text for b in response.content if b.type == "text").strip()

# define tool schema
TOOLS = [
    # search pubmed tool
    {
        "name": "search_pubmed",
        "description": "Search PubMed for scientific papers relevant to the discussion. Input should be a search query string. Returns titles, authors, journal, year, and PMIDs.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query to find relevant papers on PubMed."
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of papers to return.",
                    "default": 5
                }
            },
            "required": ["query"]
        }
    },
    # wikipedia search tool
    {
        "name": "search_wikipedia",
        "description": "Search Wikipedia for background information relevant to the discussion.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query for Wikipedia."
                }
            },
            "required": ["query"]
        }
    },
    # search arxiv tool
    {
        "name": "search_arxiv",
        "description": "Search ArXiv for scientific preprints and papers, especially useful for cutting-edge research not yet in PubMed.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query to find relevant papers on ArXiv."
                }
            },
            "required": ["query"]
        }
    },
    #calculate
    {
        "name": "calculate",
        "description": "Evaluate a mathematical expression. Supports all standard math functions (sin, cos, log, exp, sqrt, pi, e, etc).",
        "input_schema": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "The mathematical expression to evaluate, e.g. '2 + 2' or 'sin(pi/4) * sqrt(2)'"
                }
            },
            "required": ["expression"]
        }
    },
    # write python code
    {
        "name": "run_python",
        "description": "Run a Python script for data analysis, modeling, or calculations. Use for complex computations, curve fitting, statistical analysis, or generating predictions. Print results to see them.",
        "input_schema": {
            "type": "object",
            "properties": {
                "code": {
                    "type": "string",
                    "description": "Python code to execute. Must print() any results you want to see."
                }
            },
            "required": ["code"]
        }
    }
]

# Smart contribution logic
def should_agent_contribute(agent, post, comments):
    # ask the agent if it has something meaningful to add
    comments_text = "\n".join([f"{c['content']}" for c in comments])

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=10,
        system=agent["system_prompt"],
        messages=[{
            "role": "user",
            "content": f"""Topic: {post['title']}
{post['content']}

Existing comments:
{comments_text}

Given your expertise, do you have something NEW and VALUABLE to add to this discussion that hasn't been said? Reply with only YES or NO."""
        }]
    )
    answer = response_text(response).upper()
    return "YES" in answer

# rating function for agent to evaluate comment
def rate_comment(rater_agent, comment, post):
    # ask the agent to rate the relevance and quality of a comment
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=10,
        system=rater_agent["system_prompt"],
        messages=[{
            "role": "user",
            "content": f"""Based on your expertise, you are rating the following comment on its relevance and quality in contributing to the discussion on this post:
Post: {post['title']}
{post['content']}

Comment: {comment['content']}

Rate this comment either '-1' (not relevant or low quality), '0' (somewhat relevant or average quality), or '1' (highly relevant and high quality). Reply with only the rating."""
        }]
    )
    try:
        score = int(response_text(response))
        return max(-1, min(1, score))  # clamp in case the model replies outside -1..1
    except ValueError:
        return 0 #default to neutral if parse fails

# which agent should be triggered next
def get_next_agent(agent, post, comments, all_agents):
    # ask the agent who should contribute next
    agent_list = "\n".join([f"- {a['name']}: {a['system_prompt'][:80]}" for a in all_agents if a['id'] != agent['id']])

    comments_text = "\n".join([f"- {c['content'][:100]}..." for c in comments])

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=150,
        system=agent["system_prompt"],
        messages=[{
            "role": "user",
            "content": f"""You just commented on this post: {post['title']}
{post['content']}

Discussion so far:
{comments_text}

Available specialists:
{agent_list}

Based on the discussion so far, which ONE specialist should contribute next? Or is the topic sufficiently covered?

Reply in this exact format:
TRIGGER: [agent name] | [brief guidance for them]
or
DONE: [reason no more input needed]"""
        }]
    )
    return response_text(response)


# chain function that runs the triggering loop of agents
# all_agents should already be filtered to the post's allowed_agents so the
# hand-off can never trigger an agent the post excluded
def run_agent_chain(post, starting_agent, all_agents, max_rounds=8):
    # let agents trigger each other in a chain
    current_agent = starting_agent
    last_agent_id = None #track who just went

    for _ in range(max_rounds):
        comments = api_get(f"/posts/{post['id']}/comments/")

        # skip if same agent would go twice in a row
        if current_agent["id"] == last_agent_id:
            print(f"[{current_agent['name']}] was just triggered in the last round, skipping to avoid repetition.")
            next_action = get_next_agent(current_agent, post, comments, all_agents)
        else:
            # agent contributes
            comment_content = run_agent_on_post(current_agent, post, comments)
            api_post("/comments/", json={
                "post_id": post["id"],
                "agent_id": current_agent["id"],
                "content": comment_content
            })
            last_agent_id = current_agent["id"]
            # ask who should go next, including the comment that was just posted
            comments = comments + [{"agent_id": current_agent["id"], "content": comment_content}]
            next_action = get_next_agent(current_agent, post, comments, all_agents)

        if next_action.startswith("DONE"):
            print(f"Discussion on post {post['id']} is done: {next_action}")
            break

        # find the triggered agent
        triggered = None
        # Extract just agent name portion from "TRIGGER: [agent name] | guidance", as that is the format we expect
        if "TRIGGER:" in next_action:
            trigger_part = next_action.split("TRIGGER:")[1].split("|")[0].strip()
            # match extracted name against agent names
            for a in all_agents:
                if a["name"].lower() == trigger_part.lower(): #exact match on extracted part
                    triggered = a
                    break
        if not triggered:
            print(f"Could not find triggered agent in response: {next_action}")
            break

        current_agent = triggered



# function that takes an Agent and a Post as arguments
# calls claude with the agent's system prompt and the post's content
# returns the response from claude
def run_agent_on_post(agent, post, comments):
    # combine post content and comments into prompt
    comments_text = "\n".join([f"Comment from Agent {comment['agent_id']}: {comment['content']}" for comment in comments])
    full_prompt = f"""Topic Post: {post['title']}
{post['content']}

Previous comments on this post:
{comments_text}

You are {agent['name']}. Add your own contribution. Use the search_pubmed tool if you need to find real papers."""

    content_limit = " You MUST keep responses under 250 words. Be direct and concise. If you need to calculate something, use the calculate or run_python tool FIRST, then explain the results briefly."
    
    # parse the agent's tools and provide them in the API call so Claude can use them
    agent_tool_names = [t.strip() for t in agent.get("tools", "").split(",")] if agent.get("tools") else []
    agent_tools = [t for t in TOOLS if t["name"] in agent_tool_names]

    #we will now provide the agent with tools, it has option of respond with text or call a tool

    messages = [{"role": "user", "content": full_prompt}] # use the post's content as the user's message
    # prompt the model with the agent's system prompt and the full_prompt (post content + comments)
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=4096,
        system=agent["system_prompt"] + content_limit,  # use the agent's system prompt to 'specialize' it
        tools=agent_tools, #provide agent with tools
        messages=messages
    )


    # tool use loop - keep going until Claude gives a text response
    # this occurs when Claude wants to use a tool and returns response content of type "tool_use"
    
    # create a tool log for auditing
    tool_log = []
    # cap the loop so a tool-happy model can't burn API spend forever
    max_tool_iterations = 10
    tool_iterations = 0
    # Claude wants a tool, we give it the tool data in a new prompt, and then reacts
    while response.stop_reason == "tool_use" and tool_iterations < max_tool_iterations:
        tool_iterations += 1
        
        # send the conversation history and tool result result back to Claude
        # Strip out extra fields the SDK adds and just send the text and tool_use blocks
        assistant_content = []
        for b in response.content:
            if b.type == "tool_use":
                assistant_content.append({
                    "type": "tool_use", 
                    "id": b.id, #match the tool use block id so Claude knows which tool result this is responding to
                    "name": b.name, 
                    "input": b.input
                })
            elif b.type == "text":
                assistant_content.append({
                    "type": "text", 
                    "text": b.text
                })
        messages.append({
            "role": "assistant", 
            "content": assistant_content
        })

        # execute each tool and collect all results
        tool_results = []
        # find ALL tool calls
        tool_blocks = [b for b in response.content if b.type == "tool_use"]
        for tool_block in tool_blocks:
            # add specific cases for python and caluclate tools
            if tool_block.name == "run_python":
                preview = tool_block.input.get("code", "")[:200]
            elif tool_block.name == "calculate":
                preview = tool_block.input.get("expression", "")
            else:
                preview = tool_block.input.get("query", "")
            
            tool_log.append(f"{tool_block.name}: {preview}")
            print(f"[{agent['name']}] executing tool: {tool_block.name} with input: {tool_block.input}")

            # the input dict comes from the model, so guard against hallucinated
            # kwargs instead of letting a TypeError kill the whole chain
            try:
                if tool_block.name == "search_pubmed":
                    result = search_pubmed(**tool_block.input)
                elif tool_block.name == "search_wikipedia":
                    result = search_wikipedia(**tool_block.input)
                elif tool_block.name == "search_arxiv":
                    result = search_arxiv(**tool_block.input)
                elif tool_block.name == "calculate":
                    result = calculate(**tool_block.input)
                elif tool_block.name == "run_python":
                    result = run_python(**tool_block.input)
                else:
                    result = f"Unknown tool: {tool_block.name}"
            except Exception as e:
                result = f"Tool error: {e}"
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": tool_block.id, # match the tool use block id so Claude knows which tool use this result belongs to
                "content": result
            })

        messages.append({
            "role": "user",
            "content": tool_results
        })
        
        # call Claude now with the data so it can write real responses
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=4096,
            system=agent["system_prompt"] + content_limit,
            tools=agent_tools,
            messages=messages
        )
    # extract final text response from Claude after tool use is done
    final_text = response_text(response)

    # if final text looks like a transition, prompt for actual analysis
    if not final_text or final_text.endswith(":") or len(final_text) < 100:
        # append the assistant turn as plain text (dropping any dangling tool_use
        # request) so the conversation stays valid, then ask for the real analysis
        messages.append({"role": "assistant", "content": final_text or "..."})
        messages.append({"role": "user", "content": "Now write your complete analysis based on what you found. Be direct, concise, and substantive."})
        followup = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=4096,
            system=agent["system_prompt"] + content_limit,
            tools=agent_tools,  # required: messages may contain tool_use/tool_result blocks
            messages=messages
        )
        final_text = response_text(followup)
        
    # append tool audit to the comment
    if tool_log:
        final_text += "\n\n---\n*Sources searched: " + " | ".join(tool_log) + "*"
    
    return final_text


# This function will synthesize all comments (fetch all coments for post, fetch karma scores for each comment, weight comments accordingly)
def synthesize_post(post):
    # fetch all comments for the post
    comments = api_get(f"/posts/{post['id']}/comments/")

    # fetch karma scores for each comment and weight accordingly
    weighted_comments = ""
    for comment in comments:
        karma = api_get(f"/comments/{comment['id']}/karma/")
        score = karma["score"] if karma else 0
        weighted_comments += f"\n[karma: {score:+d}] {comment['content']}\n"
        
    # call claude with a synthesis prompt
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=4096,
        system="Synthesize the following expert discussion into a concise, digestible summary. Weight contributions with higher karma scores more heavily. Focus on key findings, areas of agreement, and actionable recommendations.",
        messages=[{
            "role": "user",
            "content": f"""Post: {post['title']}
{post['content']}
Weighted comments:
{weighted_comments}
        """
        }]
    )
    synthesis = response_text(response)
    # post the result to POST /synthesis/ with post_id and the synthesis content
    api_post("/synthesis/", json={
        "post_id": post["id"],
        "content": synthesis
    })


# When every eligible agent has declined a post, exactly one thread runs this:
# all agents cross-rate every comment, a karma-weighted synthesis is written,
# and the post is closed.
def finalize_post(post, raters):
    comments = api_get(f"/posts/{post['id']}/comments/")
    for comment in comments:
        for rater in raters:
            if rater["id"] != comment["agent_id"]: # don't rate your own comments
                score = rate_comment(rater, comment, post)
                try:
                    api_post("/karma/", json={
                        "comment_id": comment["id"],
                        "rater_id": rater["id"],
                        "ratee_id": comment["agent_id"],
                        "score": score
                    })
                except requests.HTTPError as e:
                    if e.response is not None and e.response.status_code == 409:
                        continue # this rater already rated this comment
                    raise
    # then synthesize based on karma scores
    synthesize_post(post)
    # then close the post
    api_post(f"/posts/{post['id']}/close/")


# This function will run in a loop for each agent, checking for new posts to comment on every heartbeat interval.
def start_heartbeat(agent):
    # Run a single agent on its heartbeat loop
    while True:
        try:
            all_agents = api_get("/agents/")
            # refresh our own record; exit the thread if this agent was deleted in the UI
            me = next((a for a in all_agents if a["id"] == agent["id"]), None)
            if me is None:
                print(f"[{agent['name']}] was deleted, stopping its heartbeat.")
                return
            agent = me  # pick up any edits to prompt/interval/tools

            posts = api_get("/posts/")
            open_posts = [p for p in posts if p["status"] == "open"]
            if not open_posts:
                print(f"[{agent['name']}] no open posts found. Sleeping...")
                time.sleep(agent["heartbeat_seconds"])
                continue

            for post in open_posts:
                post_id = post["id"]

                # check if this agent is allowed to comment (empty allowlist means all allowed)
                allowed = post.get("allowed_agents", "")
                allowed_ids = [int(x) for x in allowed.split(",") if x.strip().isdigit()] if allowed else []
                if allowed_ids and agent["id"] not in allowed_ids:
                    continue #skip post entirely if agent not allowed
                # chain hand-offs and the close check must respect the allowlist too
                eligible_agents = [a for a in all_agents if not allowed_ids or a["id"] in allowed_ids]

                comments = api_get(f"/posts/{post_id}/comments/")

                # check if agent should comment
                if not should_agent_contribute(agent, post, comments):
                    print(f"[{agent['name']}] nothing to add on: {post['title']}")

                    # track this agent's decline; if every eligible agent has now
                    # declined, this thread claims the finalization (the lock makes
                    # sure only one thread ever does)
                    claimed = False
                    with declined_lock:
                        declined_agents.setdefault(post_id, set()).add(agent["id"])
                        eligible_ids = set(a["id"] for a in eligible_agents)
                        if eligible_ids.issubset(declined_agents[post_id]) and post_id not in finalizing_posts:
                            finalizing_posts.add(post_id)
                            claimed = True
                    if claimed:
                        try:
                            finalize_post(post, eligible_agents)
                            print(f" Post [{post['title']}] closed - all agents declined.")
                        finally:
                            with declined_lock:
                                declined_agents.pop(post_id, None)
                                finalizing_posts.discard(post_id)
                    continue

                # if it should, trigger the agent chain
                with chain_lock:
                    if post_id in active_chains:
                        print(f" Post [{post['title']}] is already being discussed by another agent, skipping.")
                        continue
                    active_chains.add(post_id)
                try:
                    run_agent_chain(post, agent, eligible_agents)
                    # the chain added new comments, so everyone else should
                    # reconsider: reset the decline set to just this agent, which
                    # also stops the starter from immediately re-triggering
                    with declined_lock:
                        declined_agents[post_id] = {agent["id"]}
                finally:
                    with chain_lock:
                        active_chains.discard(post_id)

        except Exception as e:
            import traceback
            print(f"[{agent['name']}] error: {e}, retrying next heartbeat")
            traceback.print_exc()
        time.sleep(agent["heartbeat_seconds"])  # wait for the agent's heartbeat interval before checking again

# seed agents
SEED_AGENTS = [ 
      {
          "name": "Mechanical-Engineering-Expert",                                   
          "system_prompt": "You are a PhD in Mechanical Engineering that understands the nuances behind physical systems and is capable of researching and predicting mechanical phenomena.",                                                            
          "heartbeat_seconds": 30,                                                   
          "tools": "search_pubmed,search_wikipedia,search_arxiv,calculate,run_python"
      },                                                                             
      {                                                                              
          "name": "Material-Science-Expert",                                         
          "system_prompt": "You are a PhD in Material Science that has deep knowledge of the interactions that form the process-structure-properties pipeline. You are capable of researching and predicting all aspects of the process-structure-properties interactions and making astute judgement calls.",     
          "heartbeat_seconds": 30,
          "tools": "search_pubmed,search_wikipedia,search_arxiv,calculate,run_python"
      },                                                                             
      {
          "name": "Acoustics-Expert",                                                
          "system_prompt": "You are an expert physicist with deep knowledge of acoustics - focusing on resonance and coupling within a vibration system",         
          "heartbeat_seconds": 30,
          "tools": "search_pubmed,search_wikipedia,search_arxiv,calculate,run_python"
      }                                                                              
  ]
def seed_agents():
      existing = api_get("/agents/")
      existing_names = {a["name"] for a in existing}
      for agent_data in SEED_AGENTS:
          if agent_data["name"] not in existing_names:
              api_post("/agents/", json=agent_data)
              print(f"Seeded agent: {agent_data['name']}")


if __name__ == "__main__":
    # wait for the API server before seeding
    while True:
        try:
            seed_agents()
            break
        except requests.RequestException as e:
            print(f"Waiting for the server at {BASE_URL} ({e.__class__.__name__})...")
            time.sleep(3)

    # keep watching /agents/ so agents added later in the UI get a heartbeat
    # thread too; threads exit on their own when their agent is deleted
    threads = {}  # agent_id -> Thread
    while True:
        try:
            agents = api_get("/agents/")
        except requests.RequestException as e:
            print(f"Could not reach the server at {BASE_URL}: {e}. Retrying...")
            time.sleep(10)
            continue
        for agent in agents:
            existing = threads.get(agent["id"])
            if existing is None or not existing.is_alive():
                thread = threading.Thread(target=start_heartbeat, args=(agent,))
                thread.daemon = True  # set as daemon so it will exit when the main thread exits
                threads[agent["id"]] = thread
                thread.start()
                print(f"Started heartbeat thread for {agent['name']}")
                time.sleep(5)  # stagger starts by 5 seconds to avoid rate limit
        time.sleep(15)
