import sqlite3
import json
import os

db_path = 'fiscal_scraper/data/financials.db'
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

def get_metrics(ticker, stmt_type):
    cursor.execute("SELECT data_json FROM financial_reports WHERE ticker=? AND statement_type=?", (ticker, stmt_type))
    row = cursor.fetchone()
    if not row:
        return []
    
    try:
        data = json.loads(row[0])
        # Path: pageProps -> financialData -> asReported -> metrics
        metrics = data.get('pageProps', {}).get('financialData', {}).get('asReported', {}).get('metrics', [])
        
        # Extract names. Prefer 'label' (display name), fallback to 'metricName'
        names = [m.get('label') or m.get('metricName') for m in metrics]
        return names
    except:
        return []

statements = ['income-statement', 'balance-sheet', 'cash-flow-statement']
result = {}

for stmt in statements:
    metrics = get_metrics('AAPL', stmt)
    result[stmt] = metrics

# Print structure
for stmt, metrics in result.items():
    print(f"\n### {stmt} ({len(metrics)} Metrics)")
    # Print first 10, then ... then last 5 to show coverage
    if metrics:
        print(", ".join(metrics[:20]) + "...")
