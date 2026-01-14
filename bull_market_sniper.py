# /// script
# dependencies = [
#   "yfinance",
#   "pandas",
#   "requests",
#   "tenacity",
#   "python-dotenv",
# ]
# ///

import os
import json
import time
import random
from datetime import datetime
import yfinance as yf
import pandas as pd
import numpy as np
import requests
from dotenv import load_dotenv
from tenacity import retry, stop_after_attempt, wait_exponential, retry_if_exception_type

# ================= 配置区 =================
load_dotenv()
CONFIG = {
    "symbol": "QQQ",
    "ma_period": 200,
    "buy_buffer": 1.04,  # MA200 + 4% 准入
    "sell_buffer": 0.97,  # MA200 - 3% 止损
    "dip_threshold": -0.01,  # 回调 1% 加仓
    "leverage": 3,
    "state_file": "strategy_state.json",
    "feishu_webhook": os.getenv("FEISHU_WEBHOOK_1"),
}

# ================= 工具类 =================


class StateManager:
    """管理本地/仓库持仓状态"""

    def __init__(self, file_path=CONFIG["state_file"]):
        self.file_path = file_path
        # 1. 尝试加载现有状态
        self.state = self._load_state()

        # 2. 关键补丁：如果文件不存在，立即创建并写入初始状态
        # 这样即使没有任何操作，GitHub Actions 也能抓到这个新生成的文件
        if not os.path.exists(self.file_path):
            print(f"首次运行，正在创建状态文件: {self.file_path}")
            self.save(self.state["current_units"], "INITIALIZE")

    def _load_state(self):
        if os.path.exists(self.file_path):
            with open(self.file_path, "r", encoding="utf-8") as f:
                return json.load(f)
        # 默认初始状态
        return {"current_units": 0, "last_action": "INIT", "update_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    def save(self, units, action):
        self.state.update(
            {"current_units": units, "last_action": action, "update_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        )
        with open(self.file_path, "w", encoding="utf-8") as f:
            json.dump(self.state, f, indent=4, ensure_ascii=False)
        print(f"状态已持久化至本地: {self.file_path}")


class FeishuBot:
    """具备指数退避重试机制的机器人"""

    @retry(
        stop=stop_after_attempt(5),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception_type(requests.exceptions.RequestException),
    )
    def send(self, title, content, color="blue"):
        if not CONFIG["feishu_webhook"]:
            print("未配置 Webhook，仅打印日志。")
            return
        payload = {
            "msg_type": "interactive",
            "card": {
                "header": {"title": {"tag": "plain_text", "content": title}, "template": color},
                "elements": [{"tag": "div", "text": {"tag": "lark_md", "content": content}}],
            },
        }
        requests.post(CONFIG["feishu_webhook"], json=payload, timeout=10).raise_for_status()


# ================= 策略核心 =================


class StrategyEngine:
    def __init__(self):
        self.bot = FeishuBot()
        self.state = StateManager()

    def get_market_data(self, period="250d"):
        """获取数据并计算指标，增加随机延迟防限流"""
        time.sleep(random.uniform(1, 5))
        try:
            df = yf.download(CONFIG["symbol"], period=period, auto_adjust=True, multi_level_index=False, progress=False)
            if df.empty:
                return None
            df["MA200"] = df["Close"].rolling(window=CONFIG["ma_period"]).mean()
            df["Pct_Change"] = df["Close"].pct_change()
            return df.dropna(subset=["MA200"])
        except Exception as e:
            print(f"数据获取异常: {e}")
            return None

    def monitor(self):
        """执行实盘监控逻辑"""
        df = self.get_market_data()
        if df is None:
            raise Exception("无法获取市场数据")

        last_row = df.iloc[-1]
        curr_price = round(float(last_row["Close"]), 2)
        ma200 = round(float(last_row["MA200"]), 2)
        change = last_row["Pct_Change"]

        buy_line = ma200 * CONFIG["buy_buffer"]
        sell_line = ma200 * CONFIG["sell_buffer"]
        units = self.state.state["current_units"]

        # 逻辑 A：清仓 (跌破止损线)
        if units > 0 and curr_price < sell_line:
            msg = f"🚨 **清仓警报**\n价格 {curr_price} 跌破生命线 {sell_line:.2f}。立即全部清仓！"
            self.bot.send("⚠️ 策略离场信号", msg, "red")
            self.state.save(0, "SELL_ALL")

        # 逻辑 B：加仓 (牛市区 + 回调)
        elif curr_price > buy_line and change <= CONFIG["dip_threshold"]:
            if units < 5:
                new_units = units + 1
                msg = (
                    f"🎯 **入场机会**\n"
                    f"当前价格: {curr_price} ({change*100:.2f}%)\n"
                    f"加仓进度: {units}/5 -> **{new_units}/5**\n"
                    f"建议操作: 追加 20% 仓位。"
                )
                self.bot.send("🚀 策略加仓信号", msg, "green")
                self.state.save(new_units, "BUY_INCREMENT")
            else:
                print("已达到满仓状态，跳过通知。")
                self.bot.send("⚠️ 策略加仓信号", "已达到满仓状态，跳过通知。", "orange")

        else:
            print(f"[{datetime.now()}] 价格: {curr_price}，均线: {ma200}，持仓: {units}/5。无操作。")
            self.bot.send(
                "ℹ️ 策略监控日志",
                f"当前价格: {curr_price}\nMA200: {ma200}\n持仓进度: {units}/5\n无操作触发。",
                "blue",
            )


# ================= 执行入口 =================

if __name__ == "__main__":
    engine = StrategyEngine()
    try:
        # 1. 执行实盘监控
        engine.monitor()

        # 2. 如果需要本地手动回测，可解开下方代码
        # from backtest_module import BacktestEngine  # 假设你将回测类放到了独立文件

        # period = "15y"
        # data = engine.get_market_data(period=period)
        # bt = BacktestEngine(CONFIG)
        # bt.run(data)
        # summary = bt.get_summary_text(period_name=period)
        # print(summary)
        # engine.bot.send("✅ 回测完成", summary, "blue")

    except Exception as e:
        error_msg = f"脚本运行出错: {str(e)}"
        print(error_msg)
        engine.bot.send("❌ 监控脚本异常", error_msg, "orange")
