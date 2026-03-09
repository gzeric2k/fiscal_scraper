# -*- coding: utf-8 -*-
"""批量下载主要中概股财务数据"""

import asyncio
import sys
import os
import io

# 修复 Windows UTF-8 输出
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# 添加项目路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from src.fetcher import fetch_and_save_ticker

# 主要中概股列表（美国上市）- 去重
CHINESE_ADS = [
    "BABA",  # 阿里巴巴
    "JD",  # 京东
    "PDD",  # 拼多多
    "BIDU",  # 百度
    "NTES",  # 网易
    "NIO",  # 蔚来
    "XPEV",  # 小鹏汽车
    "LI",  # 理想汽车
    "BILI",  # 哔哩哔哩
    "TCOM",  # 携程
    "ZTO",  # 中通快递
    "EDU",  # 新东方
    "TAL",  # 好未来
    "TME",  # 腾讯音乐
    "BEKE",  # 贝壳
]


async def main():
    db_path = "data/financials.db"

    # 确保数据库目录存在
    os.makedirs(os.path.dirname(db_path), exist_ok=True)

    print(f"开始下载 {len(CHINESE_ADS)} 只中概股财务数据...")
    print(f"数据库路径: {db_path}")
    print("-" * 50)

    results = []
    for i, ticker in enumerate(CHINESE_ADS, 1):
        print(f"[{i}/{len(CHINESE_ADS)}] 正在下载: {ticker}...", end=" ", flush=True)
        try:
            # 增加超时到 300 秒，确保 v2 API 有足够时间响应
            result = await fetch_and_save_ticker(ticker, db_path=db_path, timeout=300)
            if result["success"]:
                saved = result["saved_count"]
                elapsed = result["elapsed_time"]
                print(f"[OK] {saved}/8 reports, {elapsed}s")
            else:
                err = result.get("error", "Unknown")
                print(f"[FAIL] {err}")
            results.append((ticker, result))
        except Exception as e:
            print(f"[ERROR] {str(e)}")
            results.append((ticker, {"success": False, "error": str(e)}))

        # 避免请求过快
        await asyncio.sleep(2)

    print("-" * 50)
    print("下载完成!")

    # 统计结果
    success_count = sum(1 for _, r in results if r.get("success"))
    total_reports = sum(r.get("saved_count", 0) for _, r in results)
    print(f"成功: {success_count}/{len(CHINESE_ADS)} 个股票")
    print(f"总计: {total_reports} 个财务报表")

    # 显示失败的股票
    failed = [(t, r.get("error")) for t, r in results if not r.get("success")]
    if failed:
        print("\n失败的股票:")
        for t, err in failed:
            print(f"  - {t}: {err}")


if __name__ == "__main__":
    asyncio.run(main())
