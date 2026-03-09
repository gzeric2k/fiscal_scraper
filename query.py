# -*- coding: utf-8 -*-
"""
Fiscal.ai 数据查询工具
======================

支持 US 和 UK 股票数据查询。

使用方法:
    from fiscal_scraper.query import FiscalQuery
    
    q = FiscalQuery('fiscal_scraper/data/financials.db')
    
    # 获取负债率
    debt_ratios = q.get_debt_ratio('AAPL')
    
    # 获取盈利能力
    profitability = q.get_profitability('AAPL')
"""

import sqlite3
import json
from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass


@dataclass
class FinancialMetric:
    """财务指标"""
    date: str
    label: str
    value: float
    currency: str = 'USD'


class FiscalQuery:
    """Fiscal.ai 数据查询接口 - 支持 US 和 UK 股票"""
    
    def __init__(self, db_path: str = 'fiscal_scraper/data/financials.db'):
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
    
    def _detect_format(self, data: dict) -> str:
        """检测数据格式: 'us' 或 'uk'"""
        if data is None:
            return 'unknown'
        # UK format: has 'metrics' at top level
        if 'metrics' in data and 'dates' in data and 'data' in data:
            return 'uk'
        # US format: has 'pageProps'
        if 'pageProps' in data:
            return 'us'
        return 'unknown'
    
    # ============ US 格式解析 ============
    
    def _parse_us_data(self, data: dict) -> Tuple[List[str], List[str], List[dict]]:
        """解析 US 股票数据 (pageProps format)"""
        page_props = data.get('pageProps', {})
        financial_data = page_props.get('financialData', {})
        as_reported = financial_data.get('asReported', {})
        
        rows = as_reported.get('data', {}).get('rows', [])
        columns = as_reported.get('data', {}).get('columns', [])
        
        # 提取日期列（跳过第一列 'metric'）
        dates = []
        date_ids = []
        for col in columns[1:]:
            dates.append(col.get('header', ''))
            date_ids.append(col.get('id', ''))
        
        return dates, date_ids, rows
    
    def _find_us_row(self, rows: List[dict], metric_name: str) -> Optional[dict]:
        """查找指定指标的行 (US 格式)"""
        for row in rows:
            if row.get('metric', {}).get('metric') == metric_name:
                return row
        return None
    
    # ============ UK 格式解析 ============
    
    def _parse_uk_data(self, data: dict, period: str = 'Annual') -> Tuple[List[dict], Dict[int, str]]:
        """
        解析 UK 股票数据
        
        Returns:
            - data_rows: list of annual/quarterly data
            - metric_map: {metric_id: metric_name}
        """
        metrics = data.get('metrics', [])
        data_dict = data.get('data', {})
        
        # 获取指定周期的数据
        period_data = data_dict.get(period, [])
        
        # 构建 metric ID -> name 映射
        metric_map = {}
        for m in metrics:
            mid = m.get('id')
            name = m.get('name', '')
            if mid and name:
                metric_map[mid] = name
        
        return period_data, metric_map
    
    def _find_uk_metric_id(self, metric_map: Dict[int, str], keywords: List[str]) -> Optional[int]:
        """查找 UK 股票的 metric ID"""
        for mid, name in metric_map.items():
            for kw in keywords:
                if kw.lower() in name.lower():
                    return mid
        return None
    
    # ============ 公开接口 ============
    
    def get_debt_ratio(self, ticker: str, period: str = 'annual') -> List[Dict]:
        """获取负债率"""
        data = self._load_data(ticker, 'balance-sheet', period)
        if not data:
            return []
        
        fmt = self._detect_format(data)
        
        if fmt == 'uk':
            return self._get_debt_ratio_uk(data, period)
        elif fmt == 'us':
            return self._get_debt_ratio_us(data)
        return []
    
    def _get_debt_ratio_us(self, data: dict) -> List[Dict]:
        """US 股票负债率"""
        dates, date_ids, rows = self._parse_us_data(data)
        
        liab_row = self._find_us_row(rows, 'Total Liabilities')
        assets_row = self._find_us_row(rows, 'Total Assets')
        
        if not liab_row or not assets_row:
            return []
        
        results = []
        for i, did in enumerate(date_ids):
            liab = liab_row.get(did, {}).get('value')
            assets = assets_row.get(did, {}).get('value')
            if liab and assets:
                results.append({
                    'date': did,
                    'label': dates[i],
                    'liabilities': liab,
                    'assets': assets,
                    'liabilities_b': round(liab / 1e9, 1),
                    'assets_b': round(assets / 1e9, 1),
                    'ratio': round(liab / assets * 100, 1)
                })
        return results
    
    def _get_debt_ratio_uk(self, data: dict, period: str) -> List[Dict]:
        """UK 股票负债率"""
        period_key = 'Annual' if period == 'annual' else 'Quarterly'
        data_rows, metric_map = self._parse_uk_data(data, period_key)
        
        # 查找 Total Assets 和 Total Liabilities
        assets_id = self._find_uk_metric_id(metric_map, ['Total Assets'])
        liab_id = self._find_uk_metric_id(metric_map, ['Total Liabilities'])
        
        if not assets_id or not liab_id:
            # 尝试从 ratios 获取
            return []
        
        results = []
        for item in data_rows:
            # 跳过预测数据
            if item.get('estimates') is not None:
                continue
            
            assets = item.get(str(assets_id)) or item.get(assets_id)
            liab = item.get(str(liab_id)) or item.get(liab_id)
            
            if assets and liab:
                year = item.get('calendarYear')
                date = item.get('reportDate')
                results.append({
                    'date': date,
                    'label': str(year),
                    'liabilities': liab,
                    'assets': assets,
                    'liabilities_b': round(liab / 1e9, 1),
                    'assets_b': round(assets / 1e9, 1),
                    'ratio': round(liab / assets * 100, 1)
                })
        
        # 按年份排序
        results.sort(key=lambda x: x['date'])
        return results
    
    def get_current_ratio(self, ticker: str, period: str = 'annual') -> List[Dict]:
        """获取流动比率"""
        data = self._load_data(ticker, 'balance-sheet', period)
        if not data:
            return []
        
        fmt = self._detect_format(data)
        
        if fmt == 'uk':
            return self._get_current_ratio_uk(ticker, period)
        elif fmt == 'us':
            return self._get_current_ratio_us(data)
        return []
    
    def _get_current_ratio_us(self, data: dict) -> List[Dict]:
        """US 流动比率"""
        dates, date_ids, rows = self._parse_us_data(data)
        
        ca_row = self._find_us_row(rows, 'Total Current Assets')
        cl_row = self._find_us_row(rows, 'Total Current Liabilities')
        
        if not ca_row or not cl_row:
            return []
        
        results = []
        for i, did in enumerate(date_ids):
            ca = ca_row.get(did, {}).get('value')
            cl = cl_row.get(did, {}).get('value')
            if ca and cl:
                results.append({
                    'date': did,
                    'label': dates[i],
                    'current_assets': ca,
                    'current_liabilities': cl,
                    'ratio': round(ca / cl, 2)
                })
        return results
    
    def _get_current_ratio_uk(self, ticker: str, period: str) -> List[Dict]:
        """UK 流动比率 - 从 ratios 获取"""
        ratios_data = self._load_data(ticker, 'ratios', period)
        if not ratios_data:
            return []
        
        period_key = 'Annual' if period == 'annual' else 'Quarterly'
        data_rows, metric_map = self._parse_uk_data(ratios_data, period_key)
        
        # 找 Current Ratio
        cr_id = self._find_uk_metric_id(metric_map, ['Current Ratio'])
        
        if not cr_id:
            return []
        
        results = []
        for item in data_rows:
            if item.get('estimates') is not None:
                continue
            
            ratio = item.get(str(cr_id)) or item.get(cr_id)
            if ratio:
                year = item.get('calendarYear')
                date = item.get('reportDate')
                results.append({
                    'date': date,
                    'label': str(year),
                    'ratio': round(ratio, 2)
                })
        results.sort(key=lambda x: x['date'])
        return results
    
    def get_cash_ratio(self, ticker: str, period: str = 'annual') -> List[Dict]:
        """获取现金比率"""
        data = self._load_data(ticker, 'balance-sheet', period)
        if not data:
            return []
        
        fmt = self._detect_format(data)
        
        if fmt == 'uk':
            return self._get_cash_ratio_uk(ticker, period)
        elif fmt == 'us':
            return self._get_cash_ratio_us(data)
        return []
    
    def _get_cash_ratio_us(self, data: dict) -> List[Dict]:
        """US 现金比率"""
        dates, date_ids, rows = self._parse_us_data(data)
        
        cash_row = self._find_us_row(rows, 'Cash and Cash Equivalents')
        cl_row = self._find_us_row(rows, 'Total Current Liabilities')
        
        if not cash_row or not cl_row:
            return []
        
        results = []
        for i, did in enumerate(date_ids):
            cash = cash_row.get(did, {}).get('value')
            cl = cl_row.get(did, {}).get('value')
            if cash and cl:
                results.append({
                    'date': did,
                    'label': dates[i],
                    'cash': cash,
                    'current_liabilities': cl,
                    'ratio': round(cash / cl * 100, 1)
                })
        return results
    
    def _get_cash_ratio_uk(self, ticker: str, period: str) -> List[Dict]:
        """UK 现金比率 - 从 ratios 获取"""
        ratios_data = self._load_data(ticker, 'ratios', period)
        if not ratios_data:
            return []
        
        period_key = 'Annual' if period == 'annual' else 'Quarterly'
        data_rows, metric_map = self._parse_uk_data(ratios_data, period_key)
        
        # 找 Cash Ratio
        cash_ratio_id = self._find_uk_metric_id(metric_map, ['Cash Ratio'])
        
        if not cash_ratio_id:
            return []
        
        results = []
        for item in data_rows:
            if item.get('estimates') is not None:
                continue
            
            ratio = item.get(str(cash_ratio_id)) or item.get(cash_ratio_id)
            if ratio:
                year = item.get('calendarYear')
                date = item.get('reportDate')
                results.append({
                    'date': date,
                    'label': str(year),
                    'ratio': round(ratio * 100, 1) if ratio < 1 else round(ratio, 1)
                })
        
        results.sort(key=lambda x: x['date'])
        return results
    
    def get_profitability(self, ticker: str, period: str = 'annual') -> List[Dict]:
        """获取盈利能力"""
        data = self._load_data(ticker, 'income-statement', period)
        if not data:
            return []
        
        fmt = self._detect_format(data)
        
        if fmt == 'uk':
            return self._get_profitability_uk(data, period)
        elif fmt == 'us':
            return self._get_profitability_us(data)
        return []
    
    def _get_profitability_us(self, data: dict) -> List[Dict]:
        """US 盈利能力"""
        dates, date_ids, rows = self._parse_us_data(data)
        
        # 尝试多种收入指标
        revenue_row = None
        for name in ['Total Revenues', 'Revenue', 'Products', 'Net Sales']:
            revenue_row = self._find_us_row(rows, name)
            if revenue_row:
                break
        
        # 尝试多种净利润
        ni_row = None
        for name in ['Net Income', 'Consolidated Net Income', 'Net Income Attributable to Common Shareholders']:
            ni_row = self._find_us_row(rows, name)
            if ni_row:
                break
        
        if not revenue_row or not ni_row:
            return []
        
        results = []
        for i, did in enumerate(date_ids):
            rev = revenue_row.get(did, {}).get('value')
            ni = ni_row.get(did, {}).get('value')
            if rev and ni:
                results.append({
                    'date': did,
                    'label': dates[i],
                    'revenue': rev,
                    'net_income': ni,
                    'revenue_b': round(rev / 1e9, 1),
                    'net_income_b': round(ni / 1e9, 1),
                    'margin': round(ni / rev * 100, 1)
                })
        return results
    
    def _get_profitability_uk(self, data: dict, period: str) -> List[Dict]:
        """UK 盈利能力"""
        period_key = 'Annual' if period == 'annual' else 'Quarterly'
        data_rows, metric_map = self._parse_uk_data(data, period_key)
        
        # 查找 Revenue 和 Net Income
        revenue_id = self._find_uk_metric_id(metric_map, ['Operating Revenues', 'Revenue', 'Total Revenues'])
        ni_id = self._find_uk_metric_id(metric_map, ['Net Income'])
        
        if not revenue_id or not ni_id:
            return []
        
        results = []
        for item in data_rows:
            if item.get('estimates') is not None:
                continue
            
            rev = item.get(str(revenue_id)) or item.get(revenue_id)
            ni = item.get(str(ni_id)) or item.get(ni_id)
            
            if rev and ni:
                year = item.get('calendarYear')
                date = item.get('reportDate')
                results.append({
                    'date': date,
                    'label': str(year),
                    'revenue': rev,
                    'net_income': ni,
                    'revenue_b': round(rev / 1e9, 1),
                    'net_income_b': round(ni / 1e9, 1),
                    'margin': round(ni / rev * 100, 1)
                })
        
        results.sort(key=lambda x: x['date'])
        return results
    
    def get_company_list(self) -> List[str]:
        """获取数据库中的公司列表"""
        conn = self._get_conn()
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT ticker FROM financial_reports ORDER BY ticker")
        return [row[0] for row in cur.fetchall()]
    
    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None


# ============ 命令行接口 ============

if __name__ == '__main__':
    import sys
    
    q = FiscalQuery()
    
    if len(sys.argv) < 2:
        print("Usage: python query.py <ticker> [debt|current|cash|profit|all]")
        print("\nExamples:")
        print("  python query.py AAPL debt")
        print("  python query.py TSCO profit")
        print("  python query.py AAPL all")
        sys.exit(1)
    
    ticker = sys.argv[1].upper()
    mode = sys.argv[2] if len(sys.argv) > 2 else 'all'
    
    print(f"\n{'='*60}")
    print(f" {ticker} Financial Analysis")
    print(f"{'='*60}\n")
    
    if mode in ('debt', 'all'):
        print("--- Debt Ratio ---")
        for r in q.get_debt_ratio(ticker):
            if 'ratio' in r:
                print(f"  {r['label']}: {r['ratio']}%")
            else:
                print(f"  {r['label']}: {r.get('liabilities_b', 'N/A')}B / {r.get('assets_b', 'N/A')}B")
        print()
    
    if mode in ('current', 'all'):
        print("--- Current Ratio ---")
        for r in q.get_current_ratio(ticker):
            print(f"  {r['label']}: {r['ratio']}")
        print()
    
    if mode in ('cash', 'all'):
        print("--- Cash Ratio ---")
        for r in q.get_cash_ratio(ticker):
            print(f"  {r['label']}: {r['ratio']}%")
        print()
    
    if mode in ('profit', 'all'):
        print("--- Profitability ---")
        for r in q.get_profitability(ticker):
            print(f"  {r['label']}: Revenue {r['revenue_b']}B, Net Income {r['net_income_b']}B, Margin {r['margin']}%")
        print()
    
    q.close()
