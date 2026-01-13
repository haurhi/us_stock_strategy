#!/usr/bin/env python
# coding=utf-8

"""
Author       : taoqitian
since        : 2026-01-13 23:34:17
LastEditors  : taoqitian
LastEditTime : 2026-01-13 23:35:23
Description  : 回测
FilePath     : /us_stock_strategy/backtest_module.py
"""

import numpy as np


class BacktestEngine:
    """
    升级版回测引擎：支持分批建仓 (Position Sizing) 与 风险指标深度计算
    """

    def __init__(self, config):
        self.config = config
        self.results = None
        self.metrics = {}

    def run(self, df):
        """
        执行完整回测流程
        :param df: 包含 'Close', 'MA200', 'Pct_Change' 的 DataFrame
        """
        data = df.copy()

        # 1. 初始化交易边界
        data["Buy_Line"] = data["MA200"] * self.config["buy_buffer"]
        data["Sell_Line"] = data["MA200"] * self.config["sell_buffer"]

        # 2. 生成每日仓位 (0.0, 0.2, 0.4, 0.6, 0.8, 1.0)
        data["Position"] = self._generate_signals(data)

        # 3. 计算策略收益
        # 注意：当日收益 = 昨日持仓比例 * (今日 TQQQ 模拟涨跌幅 - 每日管理费损耗)
        daily_drag = 0.02 / 252  # 模拟年化 2% 的杠杆管理与摩擦成本
        data["Strategy_Daily_Return"] = data["Position"].shift(1) * (
            data["Pct_Change"] * self.config["leverage"] - daily_drag
        )
        data["Strategy_Daily_Return"] = data["Strategy_Daily_Return"].fillna(0)

        # 4. 计算累计净值 (Cumulative Nav)
        data["Cum_Strategy"] = (1 + data["Strategy_Daily_Return"]).cumprod()
        data["Cum_Hold_QQQ"] = (1 + data["Pct_Change"]).cumprod()

        self.results = data
        self._calculate_metrics(data)
        return self.results

    def _generate_signals(self, data):
        """
        分批建仓核心逻辑：
        - 卖出优先级最高：一旦价格 < 卖出线，仓位立即清零 (0.0)
        - 买入/加仓逻辑：价格 > 买入线 且 当日跌幅 >= 1%，仓位增加 20% (上限 1.0)
        """
        positions = []
        current_units = 0  # 当前持有份数 (0-5)

        # 转换为列表处理，提升回测速度
        prices = data["Close"].values
        changes = data["Pct_Change"].values
        buy_lines = data["Buy_Line"].values
        sell_lines = data["Sell_Line"].values

        for i in range(len(data)):
            # A. 检查止损/清仓信号
            if current_units > 0 and prices[i] < sell_lines[i]:
                current_units = 0

            # B. 检查加仓信号 (只有在清仓信号未触发时才检查)
            elif prices[i] > buy_lines[i] and changes[i] <= self.config["dip_threshold"]:
                if current_units < 5:
                    current_units += 1

            # 记录当前仓位比例
            positions.append(current_units * 0.2)

        return positions

    def _calculate_metrics(self, data):
        """
        量化指标计算
        """
        total_days = len(data)
        years = total_days / 252

        # 1. CAGR (年化复合收益率)
        final_nav = data["Cum_Strategy"].iloc[-1]
        cagr = (final_nav) ** (1 / years) - 1

        # 2. Max Drawdown (最大回撤)
        # 计算方式：(当日净值 - 历史最高净值) / 历史最高净值
        rolling_max = data["Cum_Strategy"].cummax()
        drawdown = (data["Cum_Strategy"] - rolling_max) / rolling_max
        max_dd = drawdown.min()

        # 3. Sharpe Ratio (夏普比率 - 衡量风险回报比)
        # 假设无风险利率为 2%
        rf = 0.02 / 252
        excess_returns = data["Strategy_Daily_Return"] - rf
        if excess_returns.std() != 0:
            sharpe = np.sqrt(252) * excess_returns.mean() / excess_returns.std()
        else:
            sharpe = 0

        # 4. 统计交易活跃度
        # 仓位变动次数 (近似)
        trade_count = data["Position"].diff().abs().astype(bool).sum()

        self.metrics = {
            "total_return": f"{(final_nav - 1):.2%}",
            "cagr": f"{cagr:.2%}",
            "max_drawdown": f"{max_dd:.2%}",
            "sharpe_ratio": f"{sharpe:.2f}",
            "hold_qqq_return": f"{(data['Cum_Hold_QQQ'].iloc[-1] - 1):.2%}",
            "trade_count": int(trade_count),
        }

    def get_summary_text(self, period_name="15年"):
        """
        生成格式化的飞书报告文本
        """
        m = self.metrics
        return (
            f"📊 **牛市狙击策略回测报告 ({period_name})**\n"
            f"--- \n"
            f"💰 **累计净值**: {m['total_return']}\n"
            f"📈 **年化收益 (CAGR)**: {m['cagr']}\n"
            f"📉 **最大回撤 (MDD)**: {m['max_drawdown']}\n"
            f"⚖️ **夏普比率 (Sharpe)**: {m['sharpe_ratio']}\n"
            f"🏁 **基准 QQQ 收益**: {m['hold_qqq_return']}\n"
            f"🔄 **仓位调整次数**: {m['trade_count']} 次\n"
            f"--- \n"
            f"💡 **分批逻辑**: 5笔均衡建仓，跌破MA200-3%一键清仓。"
        )
