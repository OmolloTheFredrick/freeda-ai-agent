import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[1]))
from dotenv import load_dotenv
load_dotenv()
from freeda_app.integrations import jira_client

print("=== Test 1: board 1, no filter ===")
try:
    issues = jira_client.get_board_issues(board_id=1, max_results=5)
    print(f"Got {len(issues)} issues")
    for i in issues:
        print(f"  {i['key']}  [{i['status']}]  {i['priority']}  {i['summary'][:55]}")
except Exception as exc:
    print(f"FAILED: {type(exc).__name__}: {exc}")

print()
print("=== Test 2: board 1, open only ===")
try:
    issues = jira_client.get_board_issues(board_id=1, jql="statusCategory != Done")
    print(f"Got {len(issues)} issues")
    for i in issues[:10]:
        print(f"  {i['key']}  [{i['status']}]  {i['priority']}  {i['summary'][:55]}")
except Exception as exc:
    print(f"FAILED: {type(exc).__name__}: {exc}")

print()
print("=== Test 3: board 1 configuration ===")
try:
    import requests, json
    from freeda_app.integrations.jira_client import SITE, _auth_header
    r = requests.get(
        f"https://{SITE}/rest/agile/1.0/board/1/configuration",
        headers={**_auth_header(), "Accept": "application/json"},
        timeout=15,
    )
    print(f"status: {r.status_code}")
    data = r.json()
    print(json.dumps(data, indent=2)[:2000])
except Exception as exc:
    print(f"FAILED: {type(exc).__name__}: {exc}")
