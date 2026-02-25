import argparse
import requests
import time
from datetime import datetime
from collections import Counter
from fpdf import FPDF

parser = argparse.ArgumentParser(description="Query Choreo GraphQL API for component and endpoint data.")
parser.add_argument("access_token", help="Bearer access token for authentication")
args = parser.parse_args()

# --- Configuration ---
GRAPHQL_ENDPOINT = "https://apis.choreo.dev/projects/1.0.0/graphql"
ORG_ID = 3718  # Replace with your organization ID
ORG_HANDLER = "yashodhasamarawickrama"  # Replace with your organization handler
ACCESS_TOKEN = args.access_token
# --- Tuning ---
REQUEST_DELAY = 0.5        # Seconds between requests (rate limiting)
REQUEST_TIMEOUT = 30       # Timeout per request in seconds
MAX_RETRIES = 3            # Retry count on failure
BATCH_SIZE = 10            # Pause after every N requests
BATCH_PAUSE = 2            # Seconds to pause between batches

# --- Query to get the distinct component counts---
query = """
query GetDistinctComponentCount($orgId: Int!) {
  distinctComponentTypeCount(orgId: $orgId) {
    componentType
    count
  }
}
"""

headers = {
    "Authorization": f"Bearer {ACCESS_TOKEN}",
    "Content-Type": "application/json",
}

response = requests.post(
    GRAPHQL_ENDPOINT,
    json={"query": query, "variables": {"orgId": ORG_ID}},
    headers=headers,
)

response.raise_for_status()
result = response.json()

component_type_data = []
if "errors" in result:
    print("GraphQL errors:")
    for err in result["errors"]:
        print(f"  - {err['message']}")
else:
    component_type_data = result["data"]["distinctComponentTypeCount"]
    print(f"Summary of Component types in Organization ID {ORG_ID}:\n")
    print(f"{'Component Type':<30} {'Count':>6}")
    print("-" * 37)
    for item in component_type_data:
        print(f"{item['componentType']:<30} {item['count']:>6}")
    print("-" * 37)
    print(f"{'Total types:':<30} {len(component_type_data):>6}")
    total_count = sum(item['count'] for item in component_type_data)
    print(f"{'Total components:':<30} {total_count:>6}")


# --- Query to get the component list---

components_query = """
  query GetComponents($orgHandler: String!, $orgId: Int!) {
    projects(orgId: $orgId) {
      id
      name
      components(orgHandler: $orgHandler) {
        id
        name
        deploymentTracks {
          id
        }
      }
    }
  }
  """
# --- Query to get the endpoint list---

endpoints_query = """
  query GetEndpoints($input: QueryComponentEndpointsInput!) {
    componentEndpoints(input: $input) {
      name
      networkVisibilities
      visibility
    }
  }
  """
# --- Step 2: Collect all (componentId, versionId) pairs ---

def run_query(query, variables, retries=MAX_RETRIES):
      for attempt in range(retries):
          try:
              response = requests.post(
                  GRAPHQL_ENDPOINT,
                  json={"query": query, "variables": variables},
                  headers=headers,
                  timeout=REQUEST_TIMEOUT,
              )
              # Print the actual response body on 400
              if response.status_code == 400:
                  print("  400 Error - Response body: {}".format(response.text))
                  print("  Variables: {}".format(variables))
                  return None
              response.raise_for_status()
              result = response.json()
              if "errors" in result:
                  for err in result["errors"]:
                      print("  GraphQL error: {}".format(err["message"]))
                  return None
              return result["data"]
          except requests.exceptions.Timeout:
              print("  Timeout on attempt {}/{}".format(attempt + 1, retries))
              time.sleep(2 ** attempt)
          except requests.exceptions.RequestException as e:
              print("  Request failed: {}".format(e))
              time.sleep(2 ** attempt)
      print("  Giving up after {} retries".format(retries))
      return None
  
data = run_query(components_query, {"orgHandler": ORG_HANDLER, "orgId": ORG_ID})
pairs = []
if data:
    for project in data["projects"]:
        for component in (project.get("components") or []):
            for track in (component.get("deploymentTracks") or []):
                pairs.append((component["id"], track["id"], component["name"]))

print("=== Endpoint Visibility Summary ===")
print("Total component/track pairs to query: {}\n".format(len(pairs)))

# --- Step 3: Query endpoints with rate limiting and batching ---
visibility_counter = Counter()
request_count = 0

for comp_id, version_id, comp_name in pairs:
      ep_data = run_query(endpoints_query, {
      "input": {
          "componentId": comp_id,
          "versionId": version_id,
      }
  })

      if ep_data:
          for ep in ep_data["componentEndpoints"]:
              visibilities = ep.get("networkVisibilities") or []
              if not visibilities and ep.get("visibility"):
                  visibilities = [ep["visibility"]]
              for v in visibilities:
                  visibility_counter[v] += 1

      request_count += 1

      # Rate limiting: delay between requests
      time.sleep(REQUEST_DELAY)

      # Batch pause: longer break every N requests
      if request_count % BATCH_SIZE == 0:
          print("  Processed {}/{} ...".format(request_count, len(pairs)))
          time.sleep(BATCH_PAUSE)

# --- Results ---
print()
print("{:<30} {:>6}".format("Visibility", "Count"))
print("-" * 37)
for vis in ["Public", "Organization", "Project"]:
      print("{:<30} {:>6}".format(vis, visibility_counter.get(vis, 0)))
print("-" * 37)
print("{:<30} {:>6}".format("Total endpoints", sum(visibility_counter.values())))

# --- Generate PDF Report ---
COL_LEFT = 120
COL_RIGHT = 50
TABLE_WIDTH = COL_LEFT + COL_RIGHT

pdf = FPDF()
pdf.add_page()
pdf.set_auto_page_break(auto=True, margin=15)

# Title
pdf.set_font("Helvetica", "B", 18)
pdf.cell(0, 12, "Choreo Organization Summary Report", ln=True, align="C")
pdf.set_font("Helvetica", "", 10)
pdf.cell(0, 6, f"Organization: {ORG_HANDLER}  (ID: {ORG_ID})", ln=True, align="C")
pdf.cell(0, 6, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ln=True, align="C")
pdf.ln(8)

# --- Section 1: Component Type Summary ---
pdf.set_font("Helvetica", "B", 14)
pdf.cell(0, 10, "Component Type Summary", ln=True)
pdf.set_draw_color(200, 200, 200)

if component_type_data:
    # Table header
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_fill_color(41, 128, 185)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(COL_LEFT, 8, "Component Type", border=1, fill=True)
    pdf.cell(COL_RIGHT, 8, "Count", border=1, fill=True, align="R")
    pdf.ln()

    # Table rows
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(0, 0, 0)
    for i, item in enumerate(component_type_data):
        if i % 2 == 0:
            pdf.set_fill_color(240, 240, 240)
        else:
            pdf.set_fill_color(255, 255, 255)
        pdf.cell(COL_LEFT, 7, item["componentType"], border=1, fill=True)
        pdf.cell(COL_RIGHT, 7, str(item["count"]), border=1, fill=True, align="R")
        pdf.ln()

    # Totals
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_fill_color(220, 220, 220)
    pdf.cell(COL_LEFT, 8, "Total types", border=1, fill=True)
    pdf.cell(COL_RIGHT, 8, str(len(component_type_data)), border=1, fill=True, align="R")
    pdf.ln()
    pdf.cell(COL_LEFT, 8, "Total components", border=1, fill=True)
    pdf.cell(COL_RIGHT, 8, str(sum(item["count"] for item in component_type_data)), border=1, fill=True, align="R")
    pdf.ln()
else:
    pdf.set_font("Helvetica", "I", 10)
    pdf.cell(0, 8, "No component type data available.", ln=True)

pdf.ln(8)

# --- Section 2: Endpoint Visibility Summary ---
pdf.set_font("Helvetica", "B", 14)
pdf.cell(0, 10, "Endpoint Visibility Summary", ln=True)

pdf.set_font("Helvetica", "", 10)
pdf.cell(0, 7, f"Total component/track pairs queried: {len(pairs)}", ln=True)
pdf.ln(4)

# Table header
pdf.set_font("Helvetica", "B", 10)
pdf.set_fill_color(41, 128, 185)
pdf.set_text_color(255, 255, 255)
pdf.cell(COL_LEFT, 8, "Visibility", border=1, fill=True)
pdf.cell(COL_RIGHT, 8, "Count", border=1, fill=True, align="R")
pdf.ln()

# Table rows
pdf.set_font("Helvetica", "", 10)
pdf.set_text_color(0, 0, 0)
for i, vis in enumerate(["Public", "Organization", "Project"]):
    if i % 2 == 0:
        pdf.set_fill_color(240, 240, 240)
    else:
        pdf.set_fill_color(255, 255, 255)
    pdf.cell(COL_LEFT, 7, vis, border=1, fill=True)
    pdf.cell(COL_RIGHT, 7, str(visibility_counter.get(vis, 0)), border=1, fill=True, align="R")
    pdf.ln()

# Total
pdf.set_font("Helvetica", "B", 10)
pdf.set_fill_color(220, 220, 220)
pdf.cell(COL_LEFT, 8, "Total endpoints", border=1, fill=True)
pdf.cell(COL_RIGHT, 8, str(sum(visibility_counter.values())), border=1, fill=True, align="R")
pdf.ln()

# Save
pdf_filename = f"choreo_summary_{ORG_HANDLER}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.pdf"
pdf.output(pdf_filename)
print(f"\nPDF report saved to: {pdf_filename}")