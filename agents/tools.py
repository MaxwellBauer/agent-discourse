import requests
from langchain_community.tools import WikipediaQueryRun
from langchain_community.utilities import WikipediaAPIWrapper
from langchain_community.utilities import ArxivAPIWrapper
import subprocess
import sys


def search_pubmed(query, max_results=5):
    try:
        # Search PubMed for scientific papers
        # Step 1: Search for paper IDs
        search_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
        search_params = {
            "db": "pubmed",
            "term": query,
            "retmax": max_results,
            "retmode": "json"
        }
        search_res = requests.get(search_url, params=search_params).json()
        ids = search_res.get("esearchresult", {}).get("idlist", [])

        if not ids:
            return "No papers found."
        
        # Step 2: Fetch paper details
        fetch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"
        fetch_params = {
            "db": "pubmed",
            "id": ",".join(ids),
            "retmode": "json"
        }
        fetch_res = requests.get(fetch_url, params=fetch_params).json()

        #step 3: format results
        papers = []
        for pid in ids:
            paper = fetch_res.get("result", {}).get(pid, {})
            title = paper.get("title", "Unknown")
            authors = paper.get("authors", [])
            author_str = authors[0]["name"] + " et al." if authors else "Unknown"
            year = paper.get("pubdate", "Unknown")[:4]
            journal = paper.get("source", "Unknown")
            papers.append(f"- {author_str} ({year}). {title}. {journal}. PMID: {pid}")

        return "\n".join(papers)
    except Exception as e:
        return f"Error searching PubMed: {e}"

# search wikipedia tool
wiki_tool = WikipediaQueryRun(api_wrapper=WikipediaAPIWrapper(top_k_results=2,doc_content_chars_max=2000))
def search_wikipedia(query):
    try:
        # search wikipedia for background ifnormation
        # langchain tool wrapped:
        return wiki_tool.run(query)
    except Exception as e:
        return f"Wikipedia search unavailable: {e}"

# search arxiv tool
arxiv_tool = ArxivAPIWrapper(top_k_results=3, doc_content_chars_max=1000)
def search_arxiv(query):
    # search arxiv for preprints
    # langchain tool wrapped:
    try:
        return arxiv_tool.run(query)
    except Exception as e:
        return f"ArXiv search unavailable: {e}"

#calculate tool
def calculate(expression):
    # evaluate math safely
    try:
        #use python's eval with only math available
        import math
        allowed = {k: v for k, v in math.__dict__.items() if not k.startswith("__")}
        allowed.update({"abs": abs, "round": round, "sum": sum, "min": min, "max": max})
        result = eval(expression, {"__builtins__": {}}, allowed)
        return str(result)
    except Exception as e:
        return f"Error evaluating expression: {e}"
    
def run_python(code):
    # Run a Python script and return the output.
    # WARNING: this executes model-generated code directly on the host with no
    # sandbox (the 30s timeout is the only limit). Fine for a local demo you are
    # watching; do not expose this system to untrusted input or run it on a
    # machine you care about without sandboxing this tool first.
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],  # sys.executable: "python" isn't on PATH on modern macOS, and this keeps the venv
            capture_output=True,
            text=True,
            timeout=30
        )
        output = result.stdout
        if result.stderr:
            output += f"\nError:\n{result.stderr}"
        return output if output.strip() else "Code executed successfully with no output."
    except subprocess.TimeoutExpired:
        return "Error: Code execution timed out."
    except Exception as e:
        return f"Error running code: {e}"