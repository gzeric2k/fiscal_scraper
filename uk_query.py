# -*- coding: utf-8 -*-
"""
UK 股票数据查询工具
=================

基于数据字典的 UK 股票查询模块。

使用方法:
    from fiscal_scraper.uk_query import UKFiscalQuery
    
    q = UKFiscalQuery()
    
    # 获取 Tesco 财务摘要
    summary = q.get_financial_summary('TSCO')
    
    # 获取债务分析
    debt = q.get_debt_analysis('TSCO')
"""

import sqlite3
import json
from typing import List, Dict, Optional
# 尝试导入数据字典 (可选)
try:
    from fiscal_scraper.uk_data_dict import TSCO_FIELD_MAPPING, DATA_FILTERS
except (ImportError, ModuleNotFoundError):
    TSCO_FIELD_MAPPING = {}
    DATA_FILTERS = {}


class UKFiscalQuery:
    """UK 股票数据查询"""
    
    def __init__(self, db_path: str = 'data/financials.db'):
        self.db_path = db_path
        self._conn = None
    
    def _get_conn(self):
        if self._conn is None:
            self._conn = sqlite3.connect(self.db_path)
            self._conn.row_factory = sqlite3.Row
        return self._conn
    
    def _load_data(self, ticker: str, statement_type: str, period: str) -> dict:
        """加载原始 JSON 数据"""
        conn = self._get_conn()
        cur = conn.cursor()
        cur.execute("""
            SELECT data_json FROM financial_reports 
            WHERE ticker=? AND statement_type=? AND period=?
        """, (ticker, statement_type, period))
        row = cur.fetchone()
        if not row:
            return None
        return json.loads(row[0])
    
    def _filter_actual_data(self, data_rows: List[dict]) -> List[dict]:
        """过滤实际数据 (非预测, 非 Common Size)"""
        filtered = []
        seen_years = set()
        
        for item in data_rows:
            # 跳过预测数据
            if item.get('estimates') is not None:
                continue
            
            # 跳过 Common Size 数据
            if item.get('isCommonSize') == True:
                continue
            
            # 跳过重复年份
            year = item.get('calendarYear')
            if year and year not in seen_years:
                seen_years.add(year)
                filtered.append(item)
        
        return filtered
    
    def get_income_statement(self, ticker: str, period: str = 'annual') -> List[Dict]:
        """获取损益表数据"""
        data = self._load_data(ticker, 'income-statement', period)
        if not data:
            return []
        
        period_key = 'Annual' if period == 'annual' else 'Quarterly'
        raw_data = data.get('data', {}).get(period_key, [])
        actual_data = self._filter_actual_data(raw_data)
        
        results = []
        for item in actual_data:
            year = item.get('calendarYear')
            date = item.get('reportDate')
            
            # 提取营收数据 (key = 28)
            revenue = item.get('28', 0) or 0
            cost = item.get('1', 0) or 0
            gross_profit = revenue - cost
            gross_margin = gross_profit / revenue * 100 if revenue else 0
            
            # 税前利润率
            ptm = item.get('preTaxProfitMargin')
            pre_tax_margin = ptm * 100 if ptm else 0
            
            results.append({
                'ticker': ticker,
                'year': year,
                'date': date,
                'revenue_gbp': revenue,
                'revenue_gbp_b': round(revenue / 1e9, 1),
                'cost_gbp': cost,
                'gross_profit_gbp': gross_profit,
                'gross_profit_gbp_b': round(gross_profit / 1e9, 1),
                'gross_margin_pct': round(gross_margin, 1),
                'pre_tax_margin_pct': round(pre_tax_margin, 1),
                'currency': item.get('currency', 'GBP'),
                'exchange_rate': item.get('exchangeRate', 1.0)
            })
        
        return results
    
    def get_balance_sheet(self, ticker: str, period: str = 'annual') -> List[Dict]:
        """获取资产负债表数据"""
        data = self._load_data(ticker, 'balance-sheet', period)
        if not data:
            return []
        
        period_key = 'Annual' if period == 'annual' else 'Quarterly'
        raw_data = data.get('data', {}).get(period_key, [])
        actual_data = self._filter_actual_data(raw_data)
        
        # UK 股票字段映射
        BS_KEYS = {
            'cash': '1096',  # Cash And Equivalents
            'total_current_assets': '1008',  # Total Current Assets
            'total_assets': '1007',  # Total Assets
            'total_receivables': '1001',  # Total Receivables
            'inventory': '1043',  # Inventory
            'total_current_liabilities': '1009',  # Total Current Liabilities
            'total_liabilities': '1276',  # Total Liabilities
            'long_term_debt': '1049',  # Long-Term Debt
            'total_debt': '4173',  # Total Debt
            'net_debt': '4364',  # Net Debt
            'total_equity': '1275',  # Total Equity
            'total_liabilities_equity': '1013',  # Total Liabilities And Equity
        }
        
        results = []
        for item in actual_data:
            year = item.get('calendarYear')
            date = item.get('reportDate')
            
            # 提取数据
            total_assets = item.get(BS_KEYS['total_assets'], 0) or 0
            total_liabilities = item.get(BS_KEYS['total_liabilities'], 0) or 0
            total_equity = item.get(BS_KEYS['total_equity'], 0) or 0
            total_debt = item.get(BS_KEYS['total_debt'], 0) or 0
            net_debt = item.get(BS_KEYS['net_debt'], 0) or 0
            cash = item.get(BS_KEYS['cash'], 0) or 0
            long_term_debt = item.get(BS_KEYS['long_term_debt'], 0) or 0
            current_assets = item.get(BS_KEYS['total_current_assets'], 0) or 0
            current_liabilities = item.get(BS_KEYS['total_current_liabilities'], 0) or 0
            
            # 计算比率
            debt_ratio = (total_liabilities / total_assets * 100) if total_assets else 0
            equity_ratio = (total_equity / total_assets * 100) if total_assets else 0
            debt_to_equity = (total_liabilities / total_equity * 100) if total_equity else 0
            current_ratio = (current_assets / current_liabilities) if current_liabilities else 0
            cash_ratio = (cash / current_liabilities) if current_liabilities else 0
            
            results.append({
                'ticker': ticker,
                'year': year,
                'date': date,
                # 原始数据 (GBP)
                'total_assets_gbp': total_assets,
                'total_assets_gbp_b': round(total_assets / 1e9, 2),
                'total_liabilities_gbp': total_liabilities,
                'total_liabilities_gbp_b': round(total_liabilities / 1e9, 2),
                'total_equity_gbp': total_equity,
                'total_equity_gbp_b': round(total_equity / 1e9, 2),
                'total_debt_gbp': total_debt,
                'total_debt_gbp_b': round(total_debt / 1e9, 2),
                'net_debt_gbp': net_debt,
                'net_debt_gbp_b': round(net_debt / 1e9, 2),
                'cash_gbp': cash,
                'cash_gbp_b': round(cash / 1e9, 2),
                'long_term_debt_gbp': long_term_debt,
                # 比率
                'debt_ratio_pct': round(debt_ratio, 1),
                'equity_ratio_pct': round(equity_ratio, 1),
                'debt_to_equity_pct': round(debt_to_equity, 1),
                'current_ratio': round(current_ratio, 2),
                'cash_ratio': round(cash_ratio, 2),
                'currency': item.get('currency', 'GBP'),
            })
        
        return results
    
    def get_debt_analysis(self, ticker: str) -> Dict:
        """获取债务分析"""
        # 尝试从资产负债表获取数据
        bs = self.get_balance_sheet(ticker, 'annual')
        
        # 检查资产负债表数据是否有效
        has_bs_data = bs and any(b.get('total_assets_gbp', 0) > 0 for b in bs)
        
        # 如果没有有效的BS数据，尝试从ratios获取
        if not has_bs_data:
            bs = self._get_bs_from_ratios(ticker, 'annual')
        
        if not bs:
            return {'error': 'No balance sheet data available for ' + ticker}
        
        # 取最近5年数据
        recent = bs[:5]
        
        analysis = {
            'ticker': ticker,
            'currency': 'GBP',
            'data_source': 'fiscal.ai',
            'note': 'Balance sheet data is limited for UK stocks - using ratios where available',
            'annual_data': []
        }
        
        for item in recent:
            data_entry = {'year': item['year']}
            
            # 添加可用的数据
            if item.get('total_assets_gbp', 0) > 0:
                data_entry['total_assets_b'] = f"{item['total_assets_gbp_b']}B"
                data_entry['total_liabilities_b'] = f"{item['total_liabilities_gbp_b']}B"
                data_entry['total_equity_b'] = f"{item['total_equity_gbp_b']}B"
                data_entry['debt_ratio'] = f"{item['debt_ratio_pct']}%"
                data_entry['debt_to_equity'] = f"{item['debt_to_equity_pct']}%"
            
            if item.get('debt_ratio_value'):
                data_entry['debt_ratio'] = f"{item['debt_ratio_value']}%"
            if item.get('current_ratio'):
                data_entry['current_ratio'] = item['current_ratio']
            if item.get('cash_ratio'):
                data_entry['cash_ratio'] = item['cash_ratio']
            if item.get('roe'):
                data_entry['roe'] = f"{item['roe']*100}%"
            if item.get('roa'):
                data_entry['roa'] = f"{item['roa']*100}%"
            
            analysis['annual_data'].append(data_entry)
        
        # 计算趋势
        if len(recent) >= 2:
            latest = recent[0]
            oldest = recent[-1]
            
            trend = {}
            if latest.get('total_assets_gbp') and oldest.get('total_assets_gbp'):
                trend['assets_change_pct'] = round((latest['total_assets_gbp'] - oldest['total_assets_gbp']) / oldest['total_assets_gbp'] * 100, 1)
                trend['debt_change_pct'] = round((latest['total_liabilities_gbp'] - oldest['total_liabilities_gbp']) / oldest['total_liabilities_gbp'] * 100, 1) if oldest.get('total_liabilities_gbp') else 0
            
            if latest.get('debt_ratio_value') and oldest.get('debt_ratio_value'):
                trend['debt_ratio_change'] = round(latest['debt_ratio_value'] - oldest['debt_ratio_value'], 1)
            
            if trend:
                analysis['trend'] = trend
        
        return analysis
    
    def _get_bs_from_ratios(self, ticker: str, period: str) -> List[Dict]:
        """从 ratios 数据中获取债务相关指标"""
        data = self._load_data(ticker, 'ratios', period)
        if not data:
            return []
        
        period_key = 'Annual' if period == 'annual' else 'Quarterly'
        raw_data = data.get('data', {}).get(period_key, [])
        actual_data = self._filter_actual_data(raw_data)
        
        results = []
        for item in actual_data:
            year = item.get('calendarYear')
            
            results.append({
                'ticker': ticker,
                'year': year,
                'debt_ratio_value': round((item.get('debtRatio') or 0) * 100, 1) if item.get('debtRatio') else None,
                'current_ratio': item.get('currentRatio'),
                'cash_ratio': item.get('cashRatio'),
                'roe': item.get('returnOnEquity'),
                'roa': item.get('returnOnAssets'),
            })
        
        return results
    
    def get_financial_summary(self, ticker: str) -> Dict:
        """获取财务摘要 (综合损益表数据)"""
        income = self.get_income_statement(ticker, 'annual')
        
        if not income:
            return {'error': 'No data available'}
        
        # 取最近 5 年数据
        recent = income[:5]
        
        summary = {
            'ticker': ticker,
            'data_source': 'fiscal.ai (UK format)',
            'currency': 'GBP',
            'exchange_rate_usd': recent[0].get('exchange_rate', 1.26) if recent else 1.26,
            'annual_data': []
        }
        
        for item in recent:
            year = item['year']
            revenue = item['revenue_gbp']
            profit = item['gross_profit_gbp']
            margin = item['gross_margin_pct']
            
            # 转换为 USD (近似)
            rate = item.get('exchange_rate', 1.26)
            
            summary['annual_data'].append({
                'year': year,
                'revenue_gbp': f"{item['revenue_gbp_b']}B",
                'revenue_usd_estimate': f"${round(revenue * rate / 1e9, 1)}B",
                'gross_profit_gbp': f"{item['gross_profit_gbp_b']}B",
                'gross_margin': f"{margin}%",
                'pre_tax_margin': f"{item['pre_tax_margin_pct']}%"
            })
        
        return summary
    
    def get_full_analysis(self, ticker: str) -> Dict:
        """获取完整财务分析 (损益表 + 资产负债表 + 债务分析)"""
        income = self.get_income_statement(ticker, 'annual')
        bs = self.get_balance_sheet(ticker, 'annual')
        
        if not income or not bs:
            return {'error': 'Insufficient data'}
        
        # 合并数据
        years = set()
        for i in income:
            years.add(i['year'])
        for b in bs:
            years.add(b['year'])
        
        annual_data = []
        for year in sorted(years, reverse=True)[:5]:
            inc_item = next((i for i in income if i['year'] == year), None)
            bs_item = next((b for b in bs if b['year'] == year), None)
            
            if inc_item and bs_item:
                annual_data.append({
                    'year': year,
                    'revenue': f"{inc_item['revenue_gbp_b']}B GBP",
                    'gross_margin': f"{inc_item['gross_margin_pct']}%",
                    'total_assets': f"{bs_item['total_assets_gbp_b']}B",
                    'total_liabilities': f"{bs_item['total_liabilities_gbp_b']}B",
                    'total_equity': f"{bs_item['total_equity_gbp_b']}B",
                    'debt_ratio': f"{bs_item['debt_ratio_pct']}%",
                    'current_ratio': bs_item['current_ratio'],
                })
        
        return {
            'ticker': ticker,
            'currency': 'GBP',
            'data_source': 'fiscal.ai',
            'annual_data': annual_data
        }
    
    def get_company_list(self) -> List[str]:
        """获取数据库中的 UK 公司列表"""
        conn = self._get_conn()
        cur = conn.cursor()
        # 查找 LSE 开头的 ticker
        cur.execute("SELECT DISTINCT ticker FROM financial_reports WHERE ticker LIKE 'LSE-%' OR ticker IN ('TSCO', 'HSBA', 'BP', 'SHEL') ORDER BY ticker")
        return [row[0] for row in cur.fetchall()]
    
    def analyze_data_structure(self, ticker: str, statement_type: str = 'income-statement') -> Dict:
        """分析数据结构和可用字段 (用于调试)"""
        data = self._load_data(ticker, statement_type, 'annual')
        if not data:
            return {'error': 'No data'}
        
        # 获取 metrics 列表
        metrics = data.get('metrics', [])
        
        # 获取实际数据
        raw_data = data.get('data', {}).get('Annual', [])
        actual_data = self._filter_actual_data(raw_data)
        
        if not actual_data:
            return {'error': 'No actual data'}
        
        sample = actual_data[0]
        
        return {
            'ticker': ticker,
            'statement': statement_type,
            'metrics_count': len(metrics),
            'actual_data_count': len(actual_data),
            'sample_data_keys': list(sample.keys()),
            'sample_metrics': [
                {'id': m.get('id'), 'name': m.get('name')} 
                for m in metrics[:20]
            ]
        }
    
    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None


# ============ 命令行接口 ============

if __name__ == '__main__':
    import sys
    
    q = UKFiscalQuery()
    
    if len(sys.argv) < 2:
        print("Usage: python uk_query.py <ticker> [summary|income|balance|debt|full|analyze]")
        print("\nExamples:")
        print("  python uk_query.py TSCO summary")
        print("  python uk_query.py TSCO income")
        print("  python uk_query.py TSCO balance")
        print("  python uk_query.py TSCO debt")
        print("  python uk_query.py TSCO full")
        sys.exit(1)
    
    ticker = sys.argv[1].upper()
    mode = sys.argv[2] if len(sys.argv) > 2 else 'summary'
    
    print(f"\n{'='*60}")
    print(f" {ticker} UK Stock Analysis")
    print(f"{'='*60}\n")
    
    if mode == 'summary':
        summary = q.get_financial_summary(ticker)
        if 'error' in summary:
            print(f"Error: {summary['error']}")
        else:
            print(f"Currency: {summary['currency']}")
            print(f"Exchange Rate (USD): {summary['exchange_rate_usd']}")
            print()
            print("Annual Data:")
            for item in summary['annual_data']:
                print(f"  {item['year']}: Revenue {item['revenue_gbp']}, Margin {item['gross_margin']}")
    
    elif mode == 'income':
        for item in q.get_income_statement(ticker):
            print(f"  {item['year']}: Revenue {item['revenue_gbp_b']}B GBP, Margin {item['gross_margin_pct']}%")
    
    elif mode == 'balance':
        for item in q.get_balance_sheet(ticker):
            print(f"  {item['year']}: Assets {item['total_assets_gbp_b']}B, Liabilities {item['total_liabilities_gbp_b']}B, Equity {item['total_equity_gbp_b']}B")
            print(f"    Debt Ratio: {item['debt_ratio_pct']}%, Current Ratio: {item['current_ratio']}")
    
    elif mode == 'debt':
        debt = q.get_debt_analysis(ticker)
        if 'error' in debt:
            print(f"Error: {debt['error']}")
        else:
            if 'note' in debt:
                print(f"Note: {debt['note']}\n")
            
            print("Annual Debt/Ratio Data:")
            for item in debt['annual_data']:
                parts = [f"{item['year']}"]
                
                if item.get('total_debt_b'):
                    parts.append(f"Debt {item['total_debt_b']}")
                if item.get('net_debt_b'):
                    parts.append(f"Net Debt {item['net_debt_b']}")
                if item.get('debt_ratio'):
                    parts.append(f"Debt Ratio {item['debt_ratio']}")
                
                print(f"  {', '.join(parts)}")
                
                # 额外指标
                extras = []
                if item.get('debt_to_equity'):
                    extras.append(f"D/E: {item['debt_to_equity']}")
                if item.get('current_ratio'):
                    extras.append(f"Current: {item['current_ratio']}")
                if item.get('cash_ratio'):
                    extras.append(f"Cash: {item['cash_ratio']}")
                if item.get('roe'):
                    extras.append(f"ROE: {item['roe']}")
                if item.get('roa'):
                    extras.append(f"ROA: {item['roa']}")
                
                if extras:
                    print(f"    {', '.join(extras)}")
            
            if 'trend' in debt:
                trend = debt['trend']
                print(f"\nTrend (5-year):")
                if 'debt_ratio_change' in trend:
                    print(f"  Debt Ratio Change: {trend['debt_ratio_change']:+}%")
                if 'assets_change_pct' in trend:
                    print(f"  Assets Change: {trend['assets_change_pct']:+}%")
                if 'debt_change_pct' in trend:
                    print(f"  Debt Change: {trend['debt_change_pct']:+}%")
    
    elif mode == 'full':
        full = q.get_full_analysis(ticker)
        if 'error' in full:
            print(f"Error: {full['error']}")
        else:
            print("Full Financial Analysis:")
            for item in full['annual_data']:
                print(f"\n  {item['year']}:")
                print(f"    Revenue: {item['revenue']}, Gross Margin: {item['gross_margin']}")
                print(f"    Total Assets: {item['total_assets']}, Liabilities: {item['total_liabilities']}, Equity: {item['total_equity']}")
                print(f"    Debt Ratio: {item['debt_ratio']}, Current Ratio: {item['current_ratio']}")
    
    elif mode == 'analyze':
        result = q.analyze_data_structure(ticker)
        print(f"Metrics count: {result.get('metrics_count', 0)}")
        print(f"Actual data rows: {result.get('actual_data_count', 0)}")
        print(f"\nSample data keys: {result.get('sample_data_keys', [])}")
    
    q.close()
