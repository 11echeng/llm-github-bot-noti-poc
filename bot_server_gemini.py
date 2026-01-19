"""
Data Governance Bot - Local POC with Gemini API + FastAPI
==========================================================
A proof-of-concept that uses Google's Gemini to generate DQ rule suggestions.

Usage:
    1. pip install fastapi uvicorn requests google-generativeai
    2. Set your tokens in this file
    3. python bot_server_gemini.py
    4. In another terminal: ngrok http 8000
    5. Copy ngrok URL to GitHub webhook settings
    6. Open a PR or post comments to test!
"""

from fastapi import FastAPI, Request
import requests
import json
import hashlib
from datetime import datetime
import google.generativeai as genai

app = FastAPI(title="Data Governance Bot POC")

# =============================================================================
# CONFIGURATION - UPDATE THESE!
# =============================================================================
GITHUB_TOKEN = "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"  # Your GitHub token (ghp_xxx)
GITHUB_OWNER = "11echeng"
GITHUB_REPO = "llm-github-bot-noti-poc"  # Your test repo name (e.g., "data-gov-poc")

GEMINI_API_KEY = "AIzaSyBpl3Jb_gcGVR3uZ9wXQvTQ9731HM5L-0I"  # Your Gemini API key from https://aistudio.google.com/app/apikey
#AIzaSyBYuASTAPRllY3EuKW9ZT-pDBbJoR4C7ZE
BOT_NAME = "data-gov-bot"

# =============================================================================
# GEMINI API
# =============================================================================
def setup_gemini():
    """Configure Gemini API."""
    genai.configure(api_key=GEMINI_API_KEY)
    return genai.GenerativeModel('gemini-1.5-flash')

def ask_gemini_for_dq_rules(contract_context: str = None) -> str:
    """Ask Gemini to suggest data quality rules."""
    
    model = setup_gemini()
    
    prompt = """You are a data governance expert. Generate suggested data quality rules for a table called `daily_trades` with these columns:
- trade_id (STRING) - unique identifier
- instrument_id (STRING) - what was traded  
- trade_date (DATE) - when the trade happened
- quantity (INTEGER) - how many units
- price (FLOAT) - price per unit
- trader_id (STRING) - who made the trade

Return your response as a markdown table with EXACTLY these columns:
| Column | Dimension | Predicate | Rationale |

Include 4-6 rules covering different dimensions (uniqueness, validity, completeness, timeliness).

Put the predicate in backticks like `quantity > 0`.

After the table, add a line saying: "Reply with `@bot apply` to create these rules in BigQuery."

Keep it concise. No extra explanation needed."""

    if contract_context:
        prompt += f"\n\nAdditional context from the PR:\n{contract_context}"
    
    print("🤖 Asking Gemini for DQ suggestions...")
    
    response = model.generate_content(prompt)
    
    print("✅ Gemini responded!")
    
    return f"## 📊 Suggested Data Quality Rules\n\n{response.text}"

def ask_gemini_for_bg_terms(contract_context: str = None) -> str:
    """Ask Gemini to suggest business glossary terms."""
    
    model = setup_gemini()
    
    prompt = """You are a data governance expert. Generate business glossary terms for a trading data table called `daily_trades`.

The table has columns: trade_id, instrument_id, trade_date, quantity, price, trader_id.

Return your response as a markdown table with EXACTLY these columns:
| Term | Definition |

Include 3-5 business terms that would help analysts understand this data.

After the table, add a line saying: "Reply with `@bot apply` to add these to the glossary."

Keep definitions concise (1-2 sentences max)."""

    if contract_context:
        prompt += f"\n\nAdditional context from the PR:\n{contract_context}"
    
    print("🤖 Asking Gemini for business glossary suggestions...")
    
    response = model.generate_content(prompt)
    
    print("✅ Gemini responded!")
    
    return f"## 📖 Suggested Business Glossary Terms\n\n{response.text}"

# =============================================================================
# GITHUB API HELPER
# =============================================================================
def post_github_comment(repo_owner: str, repo_name: str, issue_number: int, body: str):
    """Post a comment to a GitHub issue/PR."""
    url = f"https://api.github.com/repos/{repo_owner}/{repo_name}/issues/{issue_number}/comments"
    headers = {
        "Authorization": f"token {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }
    response = requests.post(url, headers=headers, json={"body": body})
    if response.status_code == 201:
        print(f"✅ Posted comment to #{issue_number}")
    else:
        print(f"❌ Failed to post comment: {response.status_code} - {response.text}")
    return response

def get_comments(repo_owner: str, repo_name: str, issue_number: int):
    """Get all comments on an issue/PR."""
    url = f"https://api.github.com/repos/{repo_owner}/{repo_name}/issues/{issue_number}/comments"
    headers = {
        "Authorization": f"token {GITHUB_TOKEN}",
        "Accept": "application/vnd.github.v3+json"
    }
    response = requests.get(url, headers=headers)
    return response.json() if response.status_code == 200 else []

# =============================================================================
# MARKDOWN TABLE PARSER (Option C)
# =============================================================================
def parse_markdown_table(text: str) -> list:
    """Parse markdown tables from text. Returns list of row dicts."""
    tables = []
    lines = text.split('\n')
    
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        
        if line.startswith('|') and line.endswith('|'):
            table_lines = [line]
            i += 1
            
            while i < len(lines):
                next_line = lines[i].strip()
                if next_line.startswith('|') and next_line.endswith('|'):
                    table_lines.append(next_line)
                    i += 1
                else:
                    break
            
            if len(table_lines) >= 3:
                headers = [cell.strip() for cell in table_lines[0].split('|')[1:-1]]
                for row_line in table_lines[2:]:
                    cells = [cell.strip() for cell in row_line.split('|')[1:-1]]
                    if len(cells) == len(headers):
                        tables.append(dict(zip(headers, cells)))
        else:
            i += 1
    
    return tables

def find_suggestion_comment(comments: list) -> dict:
    """Find the most recent suggestion comment."""
    for comment in reversed(comments):
        body = comment.get("body", "")
        if "Suggested Data Quality Rules" in body or "Suggested Business Glossary" in body:
            return comment
    return None

# =============================================================================
# TRANSFORM TO "BIGQUERY" FORMAT
# =============================================================================
def transform_to_bigquery(rules: list, table_name: str = "my_table") -> dict:
    """Transform parsed rules to BigQuery format."""
    rule_templates = []
    rule_bindings = []
    seen = {}
    
    for row in rules:
        column = row.get('Column', 'unknown')
        dimension = row.get('Dimension', 'unknown')
        predicate = row.get('Predicate', '').strip('`')
        
        hash_val = hashlib.md5(predicate.encode()).hexdigest()[:8]
        template_id = f"tmpl_{dimension}_{hash_val}"
        
        if predicate not in seen:
            seen[predicate] = template_id
            rule_templates.append({
                'template_id': template_id,
                'predicate': predicate,
                'dimension': dimension,
                'created_at': datetime.utcnow().isoformat()
            })
        
        rule_bindings.append({
            'binding_id': f"bind_{table_name}_{column}_{hash_val}",
            'table_name': table_name,
            'column_name': column,
            'template_id': seen[predicate],
            'created_by': BOT_NAME,
            'created_at': datetime.utcnow().isoformat()
        })
    
    return {'rule_templates': rule_templates, 'rule_bindings': rule_bindings}

# =============================================================================
# BOT RESPONSES
# =============================================================================
def get_welcome_message() -> str:
    return """
👋 **Hello!** I'm the Data Governance Bot (powered by Gemini).

I detected a new PR! Here's what I can do:

| Command | Description |
|---------|-------------|
| `@bot suggest-dq` | Suggest data quality rules (via Gemini AI) |
| `@bot suggest-bg` | Suggest business glossary terms (via Gemini AI) |
| `@bot apply` | Apply the suggested changes |

Try commenting `@bot suggest-dq` to get started!
"""

def get_apply_response(rules: list, bq_data: dict) -> str:
    """Confirmation after applying."""
    rows = ""
    for rule in rules:
        col = rule.get('Column') or rule.get('Term') or '?'
        dim = rule.get('Dimension') or rule.get('Definition', '')[:30] or '?'
        rows += f"| {col} | {dim} | ✅ Applied |\n"
    
    return f"""
## ✅ Apply Complete!

**Parsed {len(rules)} items from the suggestion.**

| Item | Detail | Status |
|------|--------|--------|
{rows}

### Data that would be written to BigQuery:

```json
{json.dumps(bq_data, indent=2, default=str)}
```

---
🎉 In production, this would now be in BigQuery/Dataplex!
"""

def get_apply_no_suggestion_response() -> str:
    return """
❌ **No suggestions found!**

Run `@bot suggest-dq` or `@bot suggest-bg` first, then try `@bot apply`.
"""

# =============================================================================
# ENDPOINTS
# =============================================================================
@app.get("/")
async def root():
    return {"status": "healthy", "bot": BOT_NAME, "llm": "Gemini"}

@app.get("/health")
async def health():
    return {"status": "healthy", "bot": BOT_NAME}

@app.post("/webhook")
async def handle_webhook(request: Request):
    """Handle incoming GitHub webhooks."""
    event = request.headers.get('X-GitHub-Event', 'unknown')
    payload = await request.json()
    
    print(f"\n{'='*60}")
    print(f"📥 Received event: {event}")
    print(f"{'='*60}")
    
    repo = payload.get('repository', {})
    repo_owner = repo.get('owner', {}).get('login', GITHUB_OWNER)
    repo_name = repo.get('name', GITHUB_REPO)
    
    # Handle Pull Request events
    if event == 'pull_request':
        action = payload.get('action')
        pr_number = payload.get('pull_request', {}).get('number')
        
        print(f"PR #{pr_number} - Action: {action}")
        
        if action == 'opened':
            print("🆕 New PR opened! Posting welcome message...")
            post_github_comment(repo_owner, repo_name, pr_number, get_welcome_message())
    
    # Handle Issue/PR Comment events
    elif event == 'issue_comment':
        action = payload.get('action')
        comment_body = payload.get('comment', {}).get('body', '')
        issue_number = payload.get('issue', {}).get('number')
        commenter = payload.get('comment', {}).get('user', {}).get('login', '')
        
        print(f"💬 Comment on #{issue_number} by {commenter}")
        print(f"   Content: {comment_body[:100]}...")
        
        # Don't respond to bot's own comments
        if "I'm the Data Governance Bot" in comment_body or "Suggested Data Quality" in comment_body or "Apply Complete" in comment_body:
            print("   ⏭️ Skipping (bot's own comment)")
            return {"status": "skipped"}
        
        if action == 'created':
            comment_lower = comment_body.lower()
            
            if '@bot suggest-dq' in comment_lower:
                print("🔍 Command: suggest-dq")
                try:
                    response = ask_gemini_for_dq_rules()
                    post_github_comment(repo_owner, repo_name, issue_number, response)
                except Exception as e:
                    print(f"❌ Gemini error: {e}")
                    post_github_comment(repo_owner, repo_name, issue_number,
                        f"❌ Error calling Gemini API: {str(e)}")
            
            elif '@bot suggest-bg' in comment_lower:
                print("🔍 Command: suggest-bg")
                try:
                    response = ask_gemini_for_bg_terms()
                    post_github_comment(repo_owner, repo_name, issue_number, response)
                except Exception as e:
                    print(f"❌ Gemini error: {e}")
                    post_github_comment(repo_owner, repo_name, issue_number,
                        f"❌ Error calling Gemini API: {str(e)}")
            
            elif '@bot apply' in comment_lower:
                print("🔍 Command: apply")
                
                comments = get_comments(repo_owner, repo_name, issue_number)
                suggestion = find_suggestion_comment(comments)
                
                if suggestion:
                    print("   📋 Found suggestion comment, parsing...")
                    rules = parse_markdown_table(suggestion['body'])
                    
                    if rules:
                        print(f"   ✅ Parsed {len(rules)} rules")
                        bq_data = transform_to_bigquery(rules, "daily_trades")
                        
                        print("\n" + "="*60)
                        print("🎯 DATA THAT WOULD BE WRITTEN TO BIGQUERY:")
                        print("="*60)
                        print(json.dumps(bq_data, indent=2, default=str))
                        print("="*60 + "\n")
                        
                        post_github_comment(repo_owner, repo_name, issue_number,
                                          get_apply_response(rules, bq_data))
                    else:
                        print("   ❌ No rules parsed")
                        post_github_comment(repo_owner, repo_name, issue_number,
                                          get_apply_no_suggestion_response())
                else:
                    print("   ❌ No suggestion found")
                    post_github_comment(repo_owner, repo_name, issue_number,
                                      get_apply_no_suggestion_response())
            
            elif '@bot' in comment_lower:
                print("🔍 Unknown command")
                post_github_comment(repo_owner, repo_name, issue_number,
                    "🤔 Unknown command. Try `@bot suggest-dq`, `@bot suggest-bg`, or `@bot apply`")
    
    return {"status": "ok"}

# =============================================================================
# MAIN
# =============================================================================
if __name__ == '__main__':
    import uvicorn
    
    print("""
╔═══════════════════════════════════════════════════════════════╗
║       DATA GOVERNANCE BOT - POC WITH GEMINI + FASTAPI         ║
╠═══════════════════════════════════════════════════════════════╣
║  1. Set GITHUB_TOKEN, GITHUB_REPO, GEMINI_API_KEY above       ║
║  2. Run: ngrok http 8000                                      ║
║  3. Copy ngrok URL to GitHub webhook settings                 ║
║  4. Open a PR or comment to test!                             ║
╚═══════════════════════════════════════════════════════════════╝
    """)
    
    missing = []
    if not GITHUB_TOKEN:
        missing.append("GITHUB_TOKEN")
    if not GITHUB_REPO:
        missing.append("GITHUB_REPO")
    if not GEMINI_API_KEY:
        missing.append("GEMINI_API_KEY")
    
    if missing:
        print(f"⚠️  Missing: {', '.join(missing)}")
        print("   Edit this file and add them.\n")
    else:
        print("✅ All credentials configured!\n")
    
    print("🚀 Starting FastAPI server on http://localhost:8000")
    print("   Webhook endpoint: http://localhost:8000/webhook")
    print("   Health check: http://localhost:8000/health\n")
    
    uvicorn.run(app, host="0.0.0.0", port=8000)