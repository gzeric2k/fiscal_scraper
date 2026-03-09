# -*- coding: utf-8 -*-
"""
UK Stock Data Dictionary - Tesco (TSCO)
=======================================

UK 股票 (LSE) 数据格式与 US 股票不同。
此文件记录 Tesco 的数据结构和字段映射。

数据来源: fiscal.ai
数据格式: UK format (metrics + data)
"""

# UK 股票数据格式说明
# =====================
#
# UK 股票 API 返回的数据结构:
# {
#   "company": {...},
#   "metrics": [
#     {"id": 112, "name": "Operating Revenues", ...},
#     {"id": 28, "name": "Total Revenues", ...},
#     ...
#   ],
#   "dates": {...},
#   "data": {
#     "Annual": [
#       {"1": 64562000000, "4": 2544000000, ..., "calendarYear": 2025, ...},
#       ...
#     ],
#     "Quarterly": [...],
#   }
# }
#
# 重要说明: 
# - metrics 列表中的 ID 与 data 中的 key 不完全对应
# - 需要通过观察和数据匹配来确定实际字段
# - 某些年份有重复数据 (Common Size vs Regular)

# Tesco 特定字段映射 (通过数据分析确定)
# ==========================================

TSCO_FIELD_MAPPING = {
    # Income Statement
    "income-statement": {
        "revenue": {
            "key": "28",
            "name": "Total Revenues",
            "unit": "GBP",
            "description": "总营收"
        },
        "cost_of_revenue": {
            "key": "1", 
            "name": "Cost of Revenue",
            "unit": "GBP",
            "description": "营收成本"
        },
        "operating_profit": {
            "key": "calculated",
            "formula": "revenue - cost",
            "description": "营业利润 (毛利)"
        },
        "net_income": {
            "key": "2150",  # 需要验证
            "name": "Net Income",
            "unit": "GBP",
            "description": "净利润"
        },
        "pre_tax_margin": {
            "key": "preTaxProfitMargin",
            "name": "Pre-tax Profit Margin",
            "unit": "ratio",
            "description": "税前利润率"
        },
        "sga_ratio": {
            "key": "sgaToRevenue",
            "name": "SG&A to Revenue",
            "unit": "ratio",
            "description": "销售及管理费用占营收比"
        }
    },
    
    # Balance Sheet  
    "balance-sheet": {
        "cash": {
            "key": "4",
            "name": "Cash and Equivalents",
            "unit": "GBP",
            "description": "现金及等价物"
        },
        "total_assets": {
            "key": "1007",  # 需要验证
            "name": "Total Assets",
            "unit": "GBP", 
            "description": "总资产"
        },
        "total_liabilities": {
            "key": "1276",
            "name": "Total Liabilities",
            "unit": "GBP",
            "description": "总负债"
        },
        "total_equity": {
            "key": "1275",
            "name": "Total Equity", 
            "unit": "GBP",
            "description": "股东权益"
        }
    },
    
    # Cash Flow
    "cash-flow-statement": {
        "operating_cf": {
            "key": "estimated",
            "description": "经营活动现金流"
        },
        "investing_cf": {
            "key": "estimated",
            "description": "投资活动现金流"
        },
        "financing_cf": {
            "key": "estimated", 
            "description": "融资活动现金流"
        }
    },
    
    # Ratios
    "ratios": {
        "debt_ratio": {
            "key": "debtRatio",
            "name": "Debt Ratio",
            "unit": "ratio",
            "description": "负债率 = 总负债 / 总资产"
        },
        "current_ratio": {
            "key": "estimated",
            "name": "Current Ratio",
            "unit": "ratio",
            "description": "流动比率"
        },
        "cash_ratio": {
            "key": "estimated",
            "name": "Cash Ratio",
            "unit": "ratio",
            "description": "现金比率"
        },
        "roe": {
            "key": "returnOnEquity",
            "name": "Return on Equity",
            "unit": "ratio",
            "description": "净资产收益率"
        },
        "roa": {
            "key": "returnOnAssets",
            "name": "Return on Assets",
            "unit": "ratio",
            "description": "总资产收益率"
        }
    }
}

# 数据过滤规则
# ============

DATA_FILTERS = {
    # 过滤掉预测数据
    "exclude_estimates": True,
    
    # 过滤掉 Common Size 数据 (isCommonSize = False)
    "exclude_common_size": True,
    
    # 保留的字段
    "required_fields": [
        "calendarYear",
        "reportDate", 
        "currency",
        "exchangeRate"
    ]
}

# 可用财年
# =========

AVAILABLE_YEARS = {
    "TSCO": list(range(2015, 2026))
}

# 示例数据
# ========

EXAMPLE_DATA = {
    "TSCO": {
        "2025": {
            "revenue_gbp": 69.9e9,
            "cost_gbp": 64.6e9,
            "gross_profit_gbp": 5.4e9,
            "gross_margin_pct": 7.7,
            "currency": "GBP",
            "exchange_rate_usd": 1.26
        },
        "2024": {
            "revenue_gbp": 68.2e9,
            "cost_gbp": 63.3e9,
            "gross_profit_gbp": 4.9e9,
            "gross_margin_pct": 7.1,
            "currency": "GBP",
            "exchange_rate_usd": 1.27
        }
    }
}
