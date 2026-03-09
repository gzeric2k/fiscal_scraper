import sqlite3
import json
import pandas as pd
import os

db_path = 'fiscal_scraper/data/financials.db'
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

def get_2020_income_statement(ticker):
    stmt_type = 'income-statement'
    cursor.execute("SELECT data_json FROM financial_reports WHERE ticker=? AND statement_type=?", (ticker, stmt_type))
    row = cursor.fetchone()
    if not row:
        print("No data found.")
        return

    try:
        data = json.loads(row[0])
        # Path: pageProps -> financialData -> asReported
        fin_data = data.get('pageProps', {}).get('financialData', {}).get('asReported', {})
        
        dates_raw = fin_data.get('dates', [])
        date_strs = [d.get('date') for d in dates_raw]
        
        # Find index for 2020 (Fiscal year ends in Sep for AAPL)
        # Look for date close to 2020-09
        target_col_idx = -1
        target_date = ""
        for i, d in enumerate(date_strs):
            if "2020" in d:
                target_col_idx = i
                target_date = d
                break
        
        if target_col_idx == -1:
            print("2020 data not found.")
            return

        print(f"Data for {ticker} Income Statement ({target_date}):\n")
        
        rows = fin_data.get('data', {}).get('rows', [])
        
        results = []
        for row in rows:
            metric_info = row.get('metric', {})
            name = metric_info.get('name') or (metric_info.get('headers') or ['Unknown'])[0]
            
            # Get value for the specific date column
            # The row data is keyed by the date string itself
            cell = row.get(target_date, {})
            val = cell.get('value', None)
            
            # Format value
            val_str = "N/A"
            if val is not None:
                # If it's a percentage (Common Size or %Chg), format as %
                if "%" in name or "Common Size" in name:
                     val_str = f"{val:.2f}%"
                # If it's a large number, format with commas
                elif abs(val) > 1000:
                    val_str = f"{val:,.0f}"
                else:
                    val_str = str(val)
            
            results.append((name, val_str))

        # Print aligned
        for name, val in results:
            print(f"{name:<50} {val:>20}")

    except Exception as e:
        print(f"Error parsing data: {e}")

get_2020_income_statement('AAPL')
