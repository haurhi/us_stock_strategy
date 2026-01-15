import re
import time

from bs4 import BeautifulSoup
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class DataCleaner:
    """数据清洗器，负责处理和标准化从SEC网站抓取的数据"""
    
    @staticmethod
    def _to_numeric(series):
        """将字符串系列转换为数值类型，移除非数字字符"""
        if series is None:
            return None
        s = series.astype(str)
        s = s.str.replace(r"[^0-9.]", "", regex=True)  # 移除所有非数字字符
        s = s.replace("", pd.NA)
        return pd.to_numeric(s, errors="coerce")  # 强制转换为数值，无效值转为NaN

    @staticmethod
    def _split_relationship(raw_text):
        """解析内幕关系字段，分离姓名、职位和10%所有者标识"""
        if not raw_text:
            return pd.Series([None, None, False])
        lines = [line.strip() for line in str(raw_text).split("\n") if line.strip()]
        if not lines:
            return pd.Series([None, None, False])
        name = lines[0]  # 第一行是姓名
        remaining = " ".join(lines[1:])  # 剩余部分是职位信息
        return pd.Series([name, remaining.replace("10% Owner", "").strip(), "10% Owner" in remaining])

    @classmethod
    def process(cls, df, mode):
        """主处理函数，根据模式（insider或13dg）清洗数据"""
        if df is None or df.empty:
            return None
        df = df.copy()
        
        # 清理列名：移除换行符和多余空格
        df.columns = [col.replace("\n", " ").strip() for col in df.columns]
        df.rename(columns={"Symnbol": "Symbol", "Symnol": "Symbol"}, inplace=True)  # 修正拼写错误
        
        # 处理数值列：提取数字并转换为数值类型
        numeric_targets = ["Total Amount", "Average Price", "Shares Traded", "Conversion Price"]
        for col in numeric_targets:
            if col in df.columns:
                new_col_name = col.replace(" ", "_")
                df[new_col_name] = cls._to_numeric(df[col])
                if col != new_col_name:
                    df.drop(columns=[col], inplace=True)
        
        # 处理链接列：分离文本和URL
        link_cols = ["Filing", "Company Symbol", "View", "Company", "Symbol"]
        for col in link_cols:
            if col in df.columns:
                split_data = df[col].str.split("|", expand=True)  # 按|分割文本和URL
                df[f"{col}_Text"] = split_data[0].str.replace("\n", " ").str.strip()  # 文本部分
                df[f"{col}_URL"] = split_data[1] if split_data.shape[1] > 1 else ""  # URL部分
                df.drop(columns=[col], inplace=True)
        
        # 内幕交易模式特定处理
        if mode == "insider":
            # 分离交易日期和交易动作
            if "Transaction Date" in df.columns:
                split_t = df["Transaction Date"].str.split("\n", expand=True)
                df["Trans_Date"] = split_t[0].str.strip()  # 交易日期
                df["Trans_Action"] = split_t[1].str.strip() if split_t.shape[1] > 1 else ""  # 交易动作
                df.drop(columns=["Transaction Date"], inplace=True)
            
            # 解析申报日期时间
            if "Reported DateTime" in df.columns:
                df["Reported_Dt"] = pd.to_datetime(
                    df["Reported DateTime"].str.replace("\n", " "),
                    format="%Y-%m-%d %I:%M %p",  # 格式：2023-12-01 09:30 AM
                    errors="coerce",
                )
                df.drop(columns=["Reported DateTime"], inplace=True)
            
            # 解析内幕关系信息
            if "Insider Relationship" in df.columns:
                df[["Name", "Title", "Is_10%_Owner"]] = df["Insider Relationship"].apply(cls._split_relationship)
                df.drop(columns=["Insider Relationship"], inplace=True)
            
            # 解析持股信息 - 修复Martine Rothblatt的(Indirect Direct)问题
            if "Shares Owned" in df.columns:
                df["Shares_Count"] = df["Shares Owned"].str.extract(r"([\d,]+)")[0].str.replace(",", "").astype(float)
                # 改进持股类型提取：支持多种格式，包括"(Indirect Direct)"这种情况
                df["Ownership_Type"] = df["Shares Owned"].str.extract(
                    r"\((Direct|Indirect)(?:\s+(Direct|Indirect))?\)|(Direct|Indirect)(?:\s+Ownership)?"
                ).fillna("").apply(
                    lambda x: "Mixed" if pd.notna(x[0]) and pd.notna(x[1]) else 
                             x[0] if pd.notna(x[0]) else 
                             x[2] if pd.notna(x[2]) else "", 
                    axis=1
                )
                df.drop(columns=["Shares Owned"], inplace=True)
        
        # 13D/13G申报模式特定处理
        elif mode == "13dg":
            # 解析申报日期时间和交易动作 - 修正交易方向提取逻辑
            if "Reported DateTime" in df.columns:
                # 正确提取日期时间部分（第一行和第二行）
                df["Reported_Dt"] = pd.to_datetime(
                    df["Reported DateTime"].str.extract(r"(\d{4}-\d{2}-\d{2})\s*\n*\s*(\d{1,2}:\d{2}\s+[ap]m)")[0] + " " + df["Reported DateTime"].str.extract(r"(\d{4}-\d{2}-\d{2})\s*\n*\s*(\d{1,2}:\d{2}\s+[ap]m)")[1],
                    format="%Y-%m-%d %I:%M %p",
                    errors="coerce",
                )
                # 正确提取交易方向（第三行）- 改进正则表达式匹配
                df["Trans_Action"] = df["Reported DateTime"].str.extract(r"(Purchase|Sale|Unchanged|Buy|Sell)", flags=re.I)
                df.drop(columns=["Reported DateTime"], inplace=True)
            
            # 解析公司名称 - 简化提取逻辑
            if "Company Symbol_Text" in df.columns:
                # 直接从Company Symbol列提取公司名称（第一行文本）
                df["Company_Name"] = df["Company Symbol_Text"]
                df.drop(columns=["Company Symbol_Text"], inplace=True)
            
            # 解析持股比例信息
            if "Shares Owned % Owned" in df.columns:
                # 提取持股数量（支持多种格式）
                raw_shares = df["Shares Owned % Owned"].str.extract(r"([\d,.]+)")[0]
                df["Shares_Count"] = cls._to_numeric(raw_shares)  # 持股数量
                # 提取持股比例（支持百分比格式）
                df["Percent_Owned"] = df["Shares Owned % Owned"].str.extract(r"([\d.]+)%")[0].astype(float)  # 持股比例
                df.drop(columns=["Shares Owned % Owned"], inplace=True)
            
            # 解析持股变动信息
            if "Shares Vs. Prev Report" in df.columns:
                change_val = df["Shares Vs. Prev Report"].str.extract(r"([+-]?[\d,]+)")[0].str.replace(",", "")
                df["Shares_Change_Abs"] = pd.to_numeric(change_val, errors="coerce")  # 绝对变动
                df["Shares_Change_Percent"] = (
                    df["Shares Vs. Prev Report"].str.extract(r"\(([+-]?[\d.]+)%\)")[0].astype(float)  # 百分比变动
                )
                df.drop(columns=["Shares Vs. Prev Report"], inplace=True)
            
            # 提取申报类型（13D或13G）
            if "Filing_Text" in df.columns:
                df["Filing_Type"] = df["Filing_Text"].str.extract(r"(SC\s+13D|SC\s+13G|13D|13G)")[0]
        
        return df


class SECScraper:
    """SEC数据抓取器，负责从secform4.com网站抓取内幕交易和13D/13G数据"""
    
    def __init__(self, insider_id):
        """初始化抓取器，设置目标ID和HTTP会话"""
        self.insider_id = insider_id  # 目标人物或机构的ID
        self.session = self._init_session()  # 初始化HTTP会话

    def _init_session(self):
        """配置HTTP会话，包括重试策略和请求头"""
        s = requests.Session()
        # 配置重试策略：最多重试5次，指数退避
        retries = Retry(
            total=5, backoff_factor=1, status_forcelist=[500, 502, 503, 504], allowed_methods=["GET", "POST"]
        )
        s.mount("https://", HTTPAdapter(max_retries=retries))
        # 使用完整的User-Agent模拟浏览器请求，避免被网站屏蔽
        s.headers.update({"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"})
        return s

    def _parse_table(self, html, table_id):
        """解析HTML表格，提取结构化数据"""
        soup = BeautifulSoup(html, "html.parser")
        # 查找目标表格，支持多种表格ID
        table = soup.find("table", {"id": table_id}) or soup.find("table", {"id": "form13dg_filings"})
        if not table:
            return None
        
        # 提取表头
        headers = [td.get_text(separator=" ").strip() for td in table.find("thead").find_all("td")]
        
        # 提取表格行数据
        rows = []
        for tr in table.find("tbody").find_all("tr") if table.find("tbody") else table.find_all("tr"):
            cells = []
            for td in tr.find_all("td"):
                link = td.find("a")
                text = td.get_text(separator="\n").strip()
                # 将文本和URL合并，用|分隔
                cells.append(f"{text}|https://www.secform4.com{link['href']}" if link else text)
            if any(cells):  # 跳过空行
                rows.append(cells)
        
        return pd.DataFrame(rows, columns=headers if headers else None)

    def scrape(self, mode="insider", time_period=0, since_date=None):
        """主抓取函数，支持分页抓取和日期过滤"""
        # 根据模式确定URL扩展名和表格ID
        ext = "htm" if mode == "insider" else "html"
        base_url = f"https://www.secform4.com/{'insider-trading' if mode=='insider' else '13dg-history'}/{self.insider_id}.{ext}"
        table_ids = ["filing_table", "option_table"] if mode == "insider" else ["form13dg_filings"]
        
        # 设置截止日期，用于过滤旧数据
        cutoff_dt = pd.to_datetime(since_date) if since_date else None
        combined_data = {tid: [] for tid in table_ids}  # 存储不同表格的数据
        
        page = 0
        while True:
            # 构建分页URL：第一页无页码，后续页面添加页码
            url = base_url if page == 0 else base_url.replace(f".{ext}", f"-{page}.{ext}")
            try:
                # 第一页使用POST请求（包含时间参数），后续页面使用GET
                if page == 0:
                    resp = self.session.post(url, data={"timePeriod": str(time_period)}, timeout=15)
                else:
                    resp = self.session.get(url, timeout=15)
                
                # 404表示没有更多页面
                if resp.status_code == 404:
                    break
                resp.raise_for_status()  # 检查HTTP错误
                
                has_valid_new_data = False
                # 解析每个表格的数据
                for tid in table_ids:
                    raw_df = self._parse_table(resp.text, tid)
                    if raw_df is not None and not raw_df.empty:
                        cleaned = DataCleaner.process(raw_df, mode)  # 清洗数据
                        
                        # 根据截止日期过滤数据
                        if cutoff_dt is not None and "Reported_Dt" in cleaned.columns:
                            new_data = cleaned[cleaned["Reported_Dt"] >= cutoff_dt]
                            # 如果当前页面的最新数据都早于截止日期，停止抓取
                            if new_data.empty and cleaned["Reported_Dt"].max() < cutoff_dt:
                                continue
                            cleaned = new_data
                        
                        if not cleaned.empty:
                            combined_data[tid].append(cleaned)
                            has_valid_new_data = True
                
                # 如果没有有效的新数据，停止分页
                if not has_valid_new_data:
                    break
                
                page += 1
                time.sleep(1)  # 礼貌延迟，避免对服务器造成压力
                
            except Exception as e:
                print(f"Error during scraping: {e}")
                break
        
        # 合并所有页面的数据
        return {tid: pd.concat(dfs, ignore_index=True) for tid, dfs in combined_data.items() if dfs}