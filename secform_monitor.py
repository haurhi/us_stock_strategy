#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SEC Form Monitor - 监控重要人物和机构的SEC申报

依赖包:
# /// script
# dependencies = [
#   "pandas>=2.0.0",
#   "requests>=2.31.0",
#   "python-dotenv>=1.0.0",
#   "beautifulsoup4>=4.12.0"
# ]
# ///

运行方式:
uv run secform_monitor.py
或
uv run --with pandas --with requests --with python-dotenv --with beautifulsoup4 python secform_monitor.py

配置文件:
- targets_config.json: 监控目标配置，支持动态修改
- .env: 环境变量配置
- secform_state.json: 监控状态文件
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
from dotenv import load_dotenv

from secform_core import SECScraper


class FeishuBot:
    """飞书机器人，负责发送通知消息到飞书群"""

    def __init__(self, webhook):
        """初始化机器人，设置webhook地址"""
        self.webhook = webhook  # 飞书机器人的webhook URL

    def send(self, title, content, color="blue"):
        """发送消息到飞书，支持自定义标题、内容和颜色"""
        if not self.webhook:
            print("No webhook configured, skip push")
            return

        # 构建飞书消息卡片格式
        payload = {
            "msg_type": "interactive",
            "card": {
                "header": {"title": {"tag": "plain_text", "content": title}, "template": color},
                "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": content}}],
            },
        }
        try:
            requests.post(self.webhook, json=payload, timeout=10).raise_for_status()
        except Exception as e:
            print(f"failed to send feishu message: {e}")


# 加载环境变量
load_dotenv()


def load_targets_config():
    """加载目标配置文件"""
    config_file = os.getenv("TARGETS_CONFIG_FILE", "targets_config.json")
    try:
        with open(config_file, "r", encoding="utf-8") as f:
            targets = json.load(f)
            print(f"成功加载目标配置文件: {config_file}, 共 {len(targets)} 个目标")
            return targets
    except FileNotFoundError:
        print(f"警告: 目标配置文件 {config_file} 不存在，使用默认配置")
        return [
            {"id": "1043298", "name": "Jeff Bezos", "description": "亚马逊创始人"},
            {"id": "1571705", "name": "Sam Altman", "description": "OpenAI CEO"},
            {"id": "1548760", "name": "Mark Zuckerberg", "description": "Meta创始人"},
            {"id": "1494730", "name": "Elon Musk", "description": "特斯拉CEO"},
            {"id": "315090", "name": "Warren Buffett", "description": "伯克希尔CEO"},
        ]
    except Exception as e:
        print(f"错误: 加载目标配置文件失败: {e}")
        return []


# 监控配置，支持环境变量覆盖默认值
CONFIG = {
    "feishu_webhook": os.getenv("FEISHU_WEBHOOK_SEC"),  # 飞书webhook地址
    "targets": load_targets_config(),  # 从配置文件加载监控目标
    "lookback_days": int(os.getenv("SEC_LOOKBACK_DAYS", "30")),  # 默认回溯3天
    "min_insider_trade_usd": float(os.getenv("SEC_MIN_INSIDER_TRADE_USD", "1000000")),  # 最小交易金额阈值
    "min_13dg_percent_change": float(os.getenv("SEC_MIN_13DG_PCT", "0.5")),  # 最小持股变动百分比阈值
    "state_file": os.getenv("SEC_STATE_FILE", "secform_state.json"),  # 状态文件路径
    "run_forever": os.getenv("SEC_RUN_FOREVER", "0") == "1",  # 是否持续运行模式
    "interval_minutes": int(os.getenv("SEC_INTERVAL_MINUTES", "60")),  # 监控间隔（分钟）
    "targets_config_file": os.getenv("TARGETS_CONFIG_FILE", "targets_config.json"),  # 目标配置文件路径
}


def load_state():
    """加载上次运行的状态，用于避免重复通知"""
    path = CONFIG["state_file"]
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}  # 文件损坏时返回空字典
    return {}  # 文件不存在时返回空字典


def save_state(state):
    """保存当前运行状态，记录已处理的最新申报时间"""
    path = CONFIG["state_file"]
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"failed to save state: {e}")


def format_insider_row(row, target_name, target_description):
    """格式化内幕交易数据为飞书消息格式"""
    filed_dt = row.get("Reported_Dt")  # 申报日期
    trans_dt = row.get("Trans_Date")  # 交易日期
    action = row.get("Trans_Action")  # 交易动作
    symbol = row.get("Symbol_Text")  # 股票代码
    company = row.get("Company_Text")  # 公司名称
    shares = row.get("Shares_Traded")  # 交易股数
    avg_price = row.get("Average_Price")  # 平均价格
    total_amt = row.get("Total_Amount")  # 总金额
    url = row.get("Filing_URL") or row.get("View_URL") or ""  # 申报链接
    shares_owned = row.get("Shares_Count")  # 申报后持股数
    ownership = row.get("Ownership_Type")  # 持股类型
    name = row.get("Name") or target_name  # 交易人姓名
    title = row.get("Title")  # 职位信息

    # 格式化日期时间
    filed_str = filed_dt.strftime("%Y-%m-%d %H:%M") if isinstance(filed_dt, datetime) else str(filed_dt)

    # 构建消息内容
    message = (
        f"**Insider Trading Alert**\n"
        f"人物: {name} ({target_name})\n"
        f"背景: {target_description}\n"
        f"职位: {title or 'N/A'}\n"
        f"公司: {company} ({symbol})\n"
        f"动作: {action}\n"
        f"交易日: {trans_dt}\n"
        f"申报时间: {filed_str}\n"
        f"成交股数: {shares:,.0f} 股\n"
        f"成交均价: ${avg_price:,.2f}\n"
        f"成交金额: ${total_amt:,.0f}\n"
    )
    
    # 添加持股信息（如果存在）
    if pd.notna(shares_owned):
        message += f"申报后持股: {shares_owned:,.0f} 股"
        if ownership:
            if ownership == "Mixed":
                message += " (间接和直接混合持股)"
            else:
                message += f" ({ownership}持股)"
        message += "\n"
    
    message += f"[查看原文]({url})"
    
    return message


def format_13dg_row(row, target_name, target_description):
    """格式化13D/13G申报数据为飞书消息格式"""
    filed_dt = row.get("Reported_Dt")  # 申报日期
    company = row.get("Company_Name")  # 公司名称
    filer = row.get("Filing_Text") or target_name  # 申报人
    percent = row.get("Percent_Owned")  # 持股比例
    shares = row.get("Shares_Count")  # 持股数量
    change_abs = row.get("Shares_Change_Abs")  # 绝对变动
    change_pct = row.get("Shares_Change_Percent")  # 百分比变动
    url = row.get("Filing_URL") or row.get("View_URL") or ""  # 申报链接
    action = row.get("Trans_Action", "")  # 交易动作

    filed_str = filed_dt.strftime("%Y-%m-%d %H:%M") if isinstance(filed_dt, datetime) else str(filed_dt)
    
    # 根据交易动作确定动作类型
    action_lower = action.lower()
    if any(buy_word in action_lower for buy_word in ["buy", "purchase"]):
        action_type = "增持"
    elif any(sell_word in action_lower for sell_word in ["sale", "sell"]):
        action_type = "减持"
    else:
        action_type = "持股变动"

    return (
        f"**13D/13G {action_type} Alert**\n"
        f"申报人: {filer} ({target_name})\n"
        f"背景: {target_description}\n"
        f"公司: {company}\n"
        f"申报时间: {filed_str}\n"
        f"交易动作: {action}\n"
        f"最新持股: {shares:,.0f} 股, 占比 {percent:.2f}%\n"
        f"相对上一份申报变动: {change_abs:,.0f} 股 ({change_pct:.2f}%)\n"
        f"[查看原文]({url})"
    )


def filter_insider(df, min_usd, cutoff_dt):
    """过滤内幕交易数据：金额阈值和日期范围"""
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()

    # 按申报日期过滤
    if "Reported_Dt" in df.columns:
        # 将cutoff_dt转换为时区无关的pandas Timestamp类型
        cutoff_timestamp = pd.Timestamp(cutoff_dt).tz_localize(None)
        df = df[df["Reported_Dt"] >= cutoff_timestamp]

    # 金额过滤：只保留超过阈值的大额交易（买入和卖出都要关注）
    cond_amt = df["Total_Amount"] >= min_usd if "Total_Amount" in df.columns else pd.Series([False] * len(df))

    # 移除动作过滤，同时关注买入和卖出交易
    return df[cond_amt]


def filter_13dg(df, min_percent_change, cutoff_dt):
    """过滤13D/13G申报数据：变动阈值和日期范围"""
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.copy()

    # 按申报日期过滤
    if "Reported_Dt" in df.columns:
        # 将cutoff_dt转换为时区无关的pandas Timestamp类型
        cutoff_timestamp = pd.Timestamp(cutoff_dt).tz_localize(None)
        df = df[df["Reported_Dt"] >= cutoff_timestamp]

    # 变动过滤：只保留超过阈值的显著变动
    cond_change = df["Shares_Change_Percent"].abs() >= min_percent_change

    return df[cond_change]


def get_cutoff_dates(state, target_id, base_cutoff):
    """获取内幕交易和13D/13G申报的截止日期"""
    key_insider = f"insider_{target_id}"  # 内幕交易状态键
    key_13dg = f"13dg_{target_id}"  # 13D/13G状态键

    # 从状态中获取上次处理的最新时间
    last_insider = state.get(key_insider)
    last_13dg = state.get(key_13dg)

    # 默认使用基础截止日期
    cutoff_insider = base_cutoff
    cutoff_13dg = base_cutoff

    # 如果有上次处理记录，使用较晚的时间作为截止日期
    if last_insider:
        # 将字符串转换为时区感知的datetime对象
        last_insider_dt = datetime.fromisoformat(last_insider).replace(tzinfo=timezone.utc)
        cutoff_insider = max(cutoff_insider, last_insider_dt)
    if last_13dg:
        # 将字符串转换为时区感知的datetime对象
        last_13dg_dt = datetime.fromisoformat(last_13dg).replace(tzinfo=timezone.utc)
        cutoff_13dg = max(cutoff_13dg, last_13dg_dt)

    return cutoff_insider, cutoff_13dg, key_insider, key_13dg


def scrape_target_data(scraper, cutoff_insider, cutoff_13dg):
    """抓取目标的内幕交易和13D/13G数据"""
    print(f"开始抓取目标 {scraper.insider_id} 的数据...")

    # 抓取13D/13G数据，从截止日期开始
    print(f"抓取13D/13G数据，截止日期: {cutoff_13dg.strftime('%Y-%m-%d')}")
    res_13dg = scraper.scrape(mode="13dg", time_period=0, since_date=cutoff_13dg.strftime("%Y-%m-%d"))

    # 抓取内幕交易数据，从截止日期开始
    print(f"抓取内幕交易数据，截止日期: {cutoff_insider.strftime('%Y-%m-%d')}")
    res_insider = scraper.scrape(mode="insider", time_period=0, since_date=cutoff_insider.strftime("%Y-%m-%d"))

    # 提取DataFrame数据
    insider_df = next(iter(res_insider.values())) if res_insider else pd.DataFrame()
    dg_df = next(iter(res_13dg.values())) if res_13dg else pd.DataFrame()

    # 输出抓取结果统计
    print(f"内幕交易数据抓取结果: {len(insider_df)} 条记录")
    print(f"13D/13G数据抓取结果: {len(dg_df)} 条记录")

    return insider_df, dg_df


def process_target(target, state, bot):
    """处理单个目标的数据监控"""
    insider_id = target["id"]  # 目标ID
    name = target["name"]  # 目标名称
    description = target.get("description", "知名投资人")  # 目标描述

    print(f"\n=== 开始处理目标: {name} (ID: {insider_id}) ===")
    print(f"人物背景: {description}")

    # 计算基础截止日期：当前时间减去回溯天数
    now_utc = datetime.now(timezone.utc)
    base_cutoff = now_utc - timedelta(days=CONFIG["lookback_days"])
    print(f"基础截止日期: {base_cutoff.strftime('%Y-%m-%d %H:%M:%S UTC')}")

    # 获取实际的截止日期（考虑上次处理记录）
    cutoff_insider, cutoff_13dg, key_insider, key_13dg = get_cutoff_dates(state, insider_id, base_cutoff)
    print(f"内幕交易实际截止日期: {cutoff_insider.strftime('%Y-%m-%d %H:%M:%S UTC')}")
    print(f"13D/13G实际截止日期: {cutoff_13dg.strftime('%Y-%m-%d %H:%M:%S UTC')}")

    # 创建抓取器并获取数据
    scraper = SECScraper(insider_id)
    insider_df, dg_df = scrape_target_data(scraper, cutoff_insider, cutoff_13dg)

    # 处理内幕交易和13D/13G申报
    process_insider_trades(insider_df, cutoff_insider, bot, name, description, state, key_insider)
    process_13dg_filings(dg_df, cutoff_13dg, bot, name, description, state, key_13dg)

    print(f"=== 完成处理目标: {name} ===\n")


def process_insider_trades(insider_df, cutoff_insider, bot, target_name, target_description, state, state_key):
    """处理内幕交易数据并发送通知"""
    print(f"处理 {target_name} 的内幕交易数据...")

    # 过滤符合条件的内幕交易
    insider_hits = filter_insider(insider_df, CONFIG["min_insider_trade_usd"], cutoff_insider)

    if insider_hits.empty:
        print(f"{target_name} 没有符合条件的交易")
        return False  # 没有符合条件的交易

    print(f"{target_name} 发现 {len(insider_hits)} 条符合条件的交易")

    # 按申报时间排序，确保按时间顺序处理
    insider_hits = insider_hits.sort_values("Reported_Dt")

    # 发送每条交易的通知，根据交易动作使用不同颜色
    for _, row in insider_hits.iterrows():
        content = format_insider_row(row, target_name, target_description)
        action = row.get("Trans_Action", "").lower()
        
        # 根据交易动作确定颜色
        if any(buy_word in action for buy_word in ["buy", "purchase", "acquisition", "option exercise"]):
            color = "green"  # 买入：绿色
            action_type = "买入"
        elif any(sell_word in action for sell_word in ["sale", "sell", "disposition"]):
            color = "red"    # 卖出：红色
            action_type = "卖出"
        else:
            color = "orange"  # 其他：橙色
            action_type = "其他"
            
        print(f"发送 {target_name} {action_type}交易通知")
        bot.send(f"Insider Trading {target_name}", content, color)

    # 更新状态：记录已处理的最新申报时间
    latest_dt = insider_hits["Reported_Dt"].max()
    if isinstance(latest_dt, datetime):
        state[state_key] = latest_dt.isoformat()
        print(f"更新 {target_name} 内幕交易状态: {state[state_key]}")

    return True


def process_13dg_filings(dg_df, cutoff_13dg, bot, target_name, target_description, state, state_key):
    """处理13D/13G申报数据并发送通知"""
    print(f"处理 {target_name} 的13D/13G申报数据...")

    # 过滤符合条件的13D/13G申报
    dg_hits = filter_13dg(dg_df, CONFIG["min_13dg_percent_change"], cutoff_13dg)

    if dg_hits.empty:
        print(f"{target_name} 没有符合条件的13D/13G申报")
        return False  # 没有符合条件的申报

    print(f"{target_name} 发现 {len(dg_hits)} 条符合条件的13D/13G申报")

    # 按申报时间排序
    dg_hits = dg_hits.sort_values("Reported_Dt")

    # 发送每条申报的通知，根据交易动作使用不同颜色
    for _, row in dg_hits.iterrows():
        content = format_13dg_row(row, target_name, target_description)
        action = row.get("Trans_Action", "").lower()
        
        # 根据交易动作确定颜色
        if any(buy_word in action for buy_word in ["buy", "purchase"]):
            color = "green"  # 买入/增持：绿色
            action_type = "增持"
        elif any(sell_word in action for sell_word in ["sale", "sell"]):
            color = "red"    # 卖出/减持：红色
            action_type = "减持"
        else:
            color = "orange"  # 其他/不变：橙色
            action_type = "持股变动"
            
        print(f"发送 {target_name} 13D/13G{action_type}通知")
        bot.send(f"13D/13G {target_name}", content, color)

    # 更新状态
    latest_dt = dg_hits["Reported_Dt"].max()
    if isinstance(latest_dt, datetime):
        state[state_key] = latest_dt.isoformat()
        print(f"更新 {target_name} 13D/13G状态: {state[state_key]}")

    return True


def monitor_once():
    """监控所有目标的SEC申报数据"""
    print(f"\n{'='*50}")
    print(f"开始SEC申报监控 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}")

    # 重新加载目标配置，确保配置是最新的
    CONFIG["targets"] = load_targets_config()
    print(f"当前监控目标数量: {len(CONFIG['targets'])}")

    # 加载上次运行状态
    state = load_state()
    print(f"加载状态文件: {CONFIG['state_file']}")

    # 初始化飞书机器人
    bot = FeishuBot(CONFIG["feishu_webhook"])
    print(f"飞书机器人初始化: {'成功' if CONFIG['feishu_webhook'] else '未配置'}")

    # 遍历所有监控目标
    print(f"开始处理 {len(CONFIG['targets'])} 个监控目标")
    for i, target in enumerate(CONFIG["targets"], 1):
        print(f"进度: {i}/{len(CONFIG['targets'])}")
        process_target(target, state, bot)

    # 保存当前状态
    save_state(state)
    print(f"状态已保存到: {CONFIG['state_file']}")
    print(f"SEC申报监控完成 - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}\n")


def main():
    """主函数，支持单次运行和持续运行模式"""
    if CONFIG["run_forever"]:
        # 持续运行模式：无限循环，定期执行监控
        while True:
            monitor_once()
            print(f"{datetime.now().isoformat()} secform monitor sleep {CONFIG['interval_minutes']} minutes")
            time.sleep(CONFIG["interval_minutes"] * 60)
    else:
        # 单次运行模式
        monitor_once()


if __name__ == "__main__":
    main()