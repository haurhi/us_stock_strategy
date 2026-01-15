<!--
 * @Author       : taoqitian
 * @since        : 2026-01-13 20:36:35
 * @LastEditors  : taoqitian
 * @LastEditTime : 2026-01-15 21:19:27
 * @Description  : 
 * @FilePath     : /us_stock_strategy/README.md
-->
# US Stock Strategy - SEC申报监控系统

一个用于监控美国重要人物和机构SEC申报的自动化工具，支持内幕交易和13D/13G申报的实时监控与飞书通知。

## 🚀 功能特性

### 📊 监控类型
- **内幕交易监控**：监控重要人物的股票买卖行为
- **13D/13G申报监控**：监控机构持股变动情况
- **实时通知**：通过飞书机器人发送即时提醒
- **智能过滤**：基于金额阈值和变动幅度过滤重要交易

### 🔧 技术特点
- 基于`secform4.com`数据源
- 支持多目标并行监控
- 状态持久化，避免重复通知
- 可配置的监控参数
- 支持持续运行模式

## 📋 快速开始

### 环境要求
- Python 3.10+
- uv包管理器

### 安装依赖
```bash
uv sync
```

### 配置设置

1. **复制环境变量文件**
```bash
cp .env.example .env
```

2. **配置飞书webhook**
编辑`.env`文件，设置飞书机器人的webhook地址：
```env
FEISHU_WEBHOOK_SEC=your_feishu_webhook_url_here
```

3. **配置监控目标**
编辑`targets_config.json`文件，添加或修改监控目标：
```json
[
    {
        "id": "1043298",
        "name": "Jeff Bezos",
        "description": "亚马逊创始人"
    }
]
```

### 运行监控
```bash
# 单次运行
uv run python secform_monitor.py

# 持续监控模式（每60分钟运行一次）
SEC_RUN_FOREVER=1 uv run python secform_monitor.py
```

## ⚙️ 配置说明

### 环境变量配置（.env）
```env
# 飞书webhook地址（必需）
FEISHU_WEBHOOK_SEC=https://open.feishu.cn/open-apis/bot/v2/hook/xxx

# 监控参数（可选，有默认值）
SEC_LOOKBACK_DAYS=3           # 回溯天数，默认3天
SEC_MIN_INSIDER_TRADE_USD=1000000  # 内幕交易最小金额阈值，默认100万美元
SEC_MIN_13DG_PCT=0.5          # 13D/13G最小变动百分比，默认0.5%
SEC_INTERVAL_MINUTES=60       # 监控间隔（分钟），持续模式有效
SEC_RUN_FOREVER=0             # 是否持续运行，0=单次，1=持续
TARGETS_CONFIG_FILE=targets_config.json  # 目标配置文件路径
SEC_STATE_FILE=secform_state.json        # 状态文件路径
```

### 监控目标配置
每个监控目标包含以下字段：
- `id`: 在secform4.com上的唯一标识符
- `name`: 目标名称（显示用）
- `description`: 目标描述（显示用）

## 📁 项目结构

```plaintext
us_stock_strategy/
├── secform_monitor.py     # 主监控程序
├── secform_core.py        # 核心数据抓取和清洗模块
├── targets_config.json    # 监控目标配置文件
├── secform_state.json     # 监控状态文件（自动生成）
├── strategy_state.json    # 策略状态文件
├── .env                   # 环境变量配置
├── pyproject.toml         # 项目依赖配置
├── uv.lock               # 依赖锁定文件
├── .github/              # GitHub Actions配置
│   └── workflows/
│       ├── SECForm Monitor.yaml
│       └── main.yaml
├── backtest_module.py    # 回测模块
├── bull_market_sniper.py # 牛市狙击策略
└── README.md             # 项目文档
```

## 📨 通知示例

### 内幕交易通知

** Insider Trading Alert **
- 人物: Jeff Bezos (亚马逊创始人) 
- 公司: Amazon.com Inc (AMZN) 
- 动作: Sale 
- 公交易日: 2024-01-15 
- 公申报时间: 2024-01-16 09:30 
- 公成交股数: 50,000 股 
- 公成交均价: $150.25 
- 公成交金额: $7,512,500 
- 公申报后持股: 9,950,000 股 (直接持股) 
- 公查看原文

### 13D/13G申报通知

** 13D/13G 增持 Alert **
- 申报人: Baker Bros Advisors (知名生物科技投资机构) 
- 公司: Moderna Inc (MRNA) 
- 申报时间: 2024-01-16 16:45 
- 交易动作: Purchase 
- 最新持股: 5,000,000 股, 占比 6.25% 
- 相对上一份申报变动: +250,000 股 (+5.26%) 
- 查看原文

## 🛠️ 高级用法

### 自定义监控参数
可以通过环境变量灵活调整监控策略：
```bash
# 只监控超过500万美元的大额交易
SEC_MIN_INSIDER_TRADE_USD=5000000 uv run python secform_monitor.py

# 增加监控回溯天数到7天
SEC_LOOKBACK_DAYS=7 uv run python secform_monitor.py

# 降低13D/13G变动阈值到0.1%
SEC_MIN_13DG_PCT=0.1 uv run python secform_monitor.py
```

### 持续监控模式
设置持续运行模式，适合部署在服务器上：
```bash
SEC_RUN_FOREVER=1 SEC_INTERVAL_MINUTES=30 uv run python secform_monitor.py
```

## 🔍 故障排除

### 常见问题
1. **无法连接到secform4.com**
   - 检查网络连接
   - 确认网站可访问

2. **飞书通知发送失败**
   - 检查webhook地址是否正确
   - 确认机器人权限设置

3. **数据抓取为空**
   - 检查目标ID是否正确
   - 确认目标近期有申报活动

### 日志查看
程序运行时会输出详细日志，包括：
- 目标处理状态
- 数据抓取结果
- 通知发送情况

## 🤝 贡献指南
欢迎提交Issue和Pull Request来改进项目。

## 📄 许可证
MIT License

---

**注意**: 本项目仅供学习研究使用，投资有风险，决策需谨慎。