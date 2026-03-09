import sqlite3
import json
import pandas as pd
import os

# Ensure we can find the DB
db_path = 'fiscal_scraper/data/financials.db'
if not os.path.exists(db_path):
    print(f"Database not found at {db_path}")
    exit(1)

conn = sqlite3.connect(db_path)
cursor = conn.cursor()

def print_statement(ticker, stmt_type):
    print(f"\n--- {ticker} {stmt_type} ---")
    cursor.execute("SELECT data_json FROM financial_reports WHERE ticker=? AND statement_type=?", (ticker, stmt_type))
    row = cursor.fetchone()
    if not row:
        print("No data found.")
        return

    try:
        raw = json.loads(row[0])
        # Path to data: pageProps -> financialData -> asReported
        fin_data = raw.get('pageProps', {}).get('financialData', {}).get('asReported', {})
        
        if not fin_data:
            print("Invalid JSON structure (missing financialData.asReported)")
            return

        dates_raw = fin_data.get('dates', [])
        date_strs = [d.get('date') for d in dates_raw]
        
        rows = fin_data.get('data', {}).get('rows', [])
        
        parsed_data = []
        index_names = []
        
        for row in rows:
            metric_info = row.get('metric', {})
            name = metric_info.get('name') or (metric_info.get('headers') or ['Unknown'])[0]
            index_names.append(name)
            
            row_values = []
            for date in date_strs:
                cell = row.get(date, {})
                val = cell.get('value', None)
                row_values.append(val)
            parsed_data.append(row_values)

        # Create DataFrame
        # Rows = Metrics, Cols = Dates
        df = pd.DataFrame(parsed_data, index=index_names, columns=date_strs)
        
        # Format large numbers (optional)
        print(df.iloc[:15, :5].to_string())
        
    except Exception as e:
        print(f"Error parsing data: {e}")

# Run for AAPL
print_statement('AAPL', 'income-statement')
print_statement('AAPL', 'balance-sheet')
