#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Politician Trading Monitor - 监控美国国会议员的股票交易动态
数据来源: Quiver Quantitative (从 tradeData 变量提取)

依赖包:
# /// script
# dependencies = [
#   "pandas>=2.0.0",
#   "requests>=2.31.0",
#   "python-dotenv>=1.0.0",
#   "beautifulsoup4>=4.12.0",
# ]
# ///
"""
import json
import os
import re
import random
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()


class FeishuBot:
    """飞书机器人，负责发送通知消息到飞书群"""

    def __init__(self, webhook):
        self.webhook = webhook

    def send(self, title, content, color="blue"):
        if not self.webhook:
            print("No webhook configured, skip push")
            return

        payload = {
            "msg_type": "interactive",
            "card": {
                "header": {
                    "title": {"tag": "plain_text", "content": title},
                    "template": color,
                },
                "elements": [
                    {"tag": "div", "text": {"tag": "lark_md", "content": content}}
                ],
            },
        }
        try:
            requests.post(self.webhook, json=payload, timeout=10).raise_for_status()
        except Exception as e:
            print(f"failed to send feishu message: {e}")


CONFIG = {
    "feishu_webhook": os.getenv("FEISHU_WEBHOOK_POLITICIAN"),
    "cookie": os.getenv("QUIVER_COOKIE"),
    "config_file": "politician_config.json",
    "state_file": "politician_state.json",
    "user_agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36",
}


def load_config():
    try:
        with open(CONFIG["config_file"], "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"Error loading config: {e}")
        return []


def load_state():
    if os.path.exists(CONFIG["state_file"]):
        try:
            with open(CONFIG["state_file"], "r", encoding="utf-8") as f:
                return json.load(f)
        except:
            return {}
    return {}


def save_state(state):
    try:
        with open(CONFIG["state_file"], "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"Error saving state: {e}")


def extract_trade_data(html_content):
    """从 HTML 中提取变量内容，支持 let tradeData 或 var tradeData"""
    pattern = r"(?:let|var)\s+tradeData\s*=\s*(\[\[.*?\]\]);"
    match = re.search(pattern, html_content, re.DOTALL)
    if not match:
        return None

    try:
        data_str = match.group(1)
        data = json.loads(data_str)
        return data
    except Exception as e:
        print(f"Failed to parse tradeData JSON: {e}")
        return None


def fetch_politician_trades(url):
    headers = {"User-Agent": CONFIG["user_agent"]}
    if CONFIG["cookie"]:
        headers["Cookie"] = CONFIG["cookie"]

    try:
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        return extract_trade_data(response.text)
    except Exception as e:
        print(f"Error fetching data from {url}: {e}")
        return None


def process_politician(p_info, state, bot):
    name = p_info["name"]
    url = p_info["url"]
    p_id = p_info["id"]
    description = p_info.get("description", "")

    print(f"\n--- Checking {name} ---")
    raw_data = fetch_politician_trades(url)

    if not raw_data:
        print(f"No trade data found in HTML for {name}")
        return

    # 数据列映射 (根据 Quiver 页面 JSON 结构)
    # [0:Ticker, 1:Transaction, 2:Filed Date, 3:Transaction Date, 4:Description, ..., 7:ID, 8:Company, 10:Amount Range]

    trades = []
    for item in raw_data:
        # 确保关键索引存在
        if len(item) < 11:
            continue
        trades.append(
            {
                "ticker": item[0],
                "trans": item[1],
                "filed_date": item[2],
                "trans_date": item[3],
                "desc": item[4],
                "company": item[8],
                "amount_range": item[10],
                "id": item[7],
            }
        )

    # 按申报日期降序排列（最新在前）
    trades.sort(key=lambda x: x["filed_date"], reverse=True)

    last_processed_id = state.get(p_id)

    if not last_processed_id:
        print(
            f"First run for {name}. Setting initial state and pushing only the latest trade."
        )
        if trades:
            # 初次运行，只推送最新的一条
            new_trades = [trades[0]]
        else:
            new_trades = []
    else:
        # 寻找所有比上次处理 ID 更先进的交易
        new_trades = []
        for t in trades:
            if t["id"] == last_processed_id:
                break
            new_trades.append(t)

    if not new_trades:
        print(f"No new updates for {name}.")
    else:
        print(f"Found {len(new_trades)} new transactions.")
        # 发送通知 (按日期正序，先处理旧的)
        for t in reversed(new_trades):
            # 颜色逻辑：买入/增持用绿色，卖出用红色
            action = str(t["trans"]).lower()
            color = "green" if any(x in action for x in ["purchase", "buy"]) else "red"

            filed_clean = (
                t["filed_date"].split("T")[0]
                if "T" in t["filed_date"]
                else t["filed_date"]
            )
            trans_clean = (
                t["trans_date"].split("T")[0]
                if "T" in t["trans_date"]
                else t["trans_date"]
            )

            content = (
                f"**Congress Trading New Alert**\n"
                f"议员: {name}\n"
                f"背景: {description}\n"
                f"股票: {t['ticker']} ({t['company'] or 'N/A'})\n"
                f"动作: {t['trans']}\n"
                f"描述: {t['desc'] or '无'}\n"
                f"金额: {t['amount_range']}\n"
                f"交易日: {trans_clean}\n"
                f"披露日: {filed_clean}\n"
                f"[查看详情]({url})"
            )
            bot.send(f"Congress: {name} - {t['ticker']}", content, color)

    # 更新状态：记录当前最新交易的 ID
    if trades:
        state[p_id] = trades[0]["id"]


def main():
    print(f"Starting Politician Monitor at {datetime.now()}")
    config = load_config()
    state = load_state()
    bot = FeishuBot(CONFIG["feishu_webhook"])

    for p in config:
        process_politician(p, state, bot)
        # Random sleep to avoid 429 errors (5 to 10 seconds)
        sleep_time = random.uniform(5, 10)
        print(f"Sleeping for {sleep_time:.2f} seconds...")
        time.sleep(sleep_time)

    save_state(state)
    print("Monitor process finished.")


if __name__ == "__main__":
    main()
