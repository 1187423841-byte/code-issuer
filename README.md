# 🎄 专属码发放系统（独立版）

一个**零第三方依赖**的专属码发放与兑付登记系统，复刻自「圣诞宣发帖·下午茶兑换活动方案」，可独立部署在任意有 Python 的机器上，不依赖钉钉内网。

## ✨ 功能

| 模块 | 说明 |
|------|------|
| 🎁 发放端 | 输入姓名 + 部门 → 生成唯一 `PP####` 专属码 → 写入发放台账 → 生成登记二维码 |
| 📱 登记端 | 员工扫码/点链接进入，填专属码 + 姓名 + 店铺 + 价格 + 凭证 → 自动校验有效性、有效期、姓名匹配 |
| 📊 台账中心 | 发放台账 + 凭证收集台账实时查看，统计转化率，一键导出 CSV |
| 🔔 DING 通知 | 预留 Webhook 接口，可配置钉钉群机器人自动推送专属码与登记链接 |
| 🎨 二维码 | 纯 JS 生成 SVG 二维码，已通过独立解码器验证可正常扫描 |

## 🚀 快速开始

### 前置条件
- Python 3.7+（**无需 pip install 任何库**）

### 启动
```bash
cd code-issuer
python app/server.py
```
浏览器打开 <http://127.0.0.1:8791>

就这么简单——没有依赖安装、没有数据库配置、没有环境变量。

## ⚙️ 配置

编辑 `config.json`：

| 字段 | 说明 | 默认 |
|------|------|------|
| `base_url` | 系统对外访问地址。填 `auto`（或留默认的 `127.0.0.1`）时，二维码会**按实际访问域名自动生成**，部署到公网无需改动；也可显式填固定域名强制指定 | `http://127.0.0.1:8791` |
| `activity_name` | 活动名称 | 圣诞宣发帖 · 下午茶兑换 |
| `code_prefix` | 专属码前缀 | `PP` |
| `code_length` | 专属码位数 | `4` |
| `code_valid_days` | 专属码有效期（天） | `7` |
| `departments` | 可选部门列表 | 9 个部门 |
| `ding_enabled` | 是否启用 DING 通知 | `false` |
| `ding_webhook` | 钉钉机器人 Webhook 地址 | 空 |
| `ding_template` | DING 文案模板，支持 `{code}` `{register_url}` `{name}` `{department}` `{expire_date}` 占位符 | 内置圣诞文案 |

### 启用 DING 通知
1. 在钉钉群 → 群设置 → 智能群助手 → 添加「自定义机器人」
2. 复制 Webhook 地址填入 `ding_webhook`
3. 设置 `ding_enabled` 为 `true`
4. 重启系统，发放时会自动推送

> 安全提示：如机器人启用了「加签」，需额外配置签名（当前版本预留接口，可按钉钉文档扩展）。

## 🌐 部署到公网 / 外部运行

### 方式一：直接运行
```bash
HOST=0.0.0.0 PORT=8791 python app/server.py
```
用 Nginx 反向代理 8791 端口，并把 `config.json` 的 `base_url` 改为公网域名。

### 方式二：Docker
```bash
docker build -t code-issuer .
docker run -d -p 8791:8791 -v $(pwd)/data:/app/data -v $(pwd)/config.json:/app/config.json code-issuer
```

### 方式三：Docker Compose
```bash
docker-compose up -d
```

## 🗂️ 数据存储

数据保存在 `data/issuer.db`（SQLite 单文件），包含两张表：
- `codes`：专属码发放台账
- `vouchers`：凭证收集汇总台账

备份只需复制该文件；清空数据删除后重启即可自动重建。

## 📁 目录结构

```
code-issuer/
├── app/server.py          # 后端服务（标准库）
├── static/
│   ├── index.html         # 发放端
│   ├── register.html      # 登记端
│   ├── ledger.html        # 台账中心
│   ├── qr.js              # 纯 JS 二维码生成器
│   └── style.css          # 圣诞主题样式
├── tests/verify_qr.py     # 二维码解码验证器
├── data/                  # SQLite 数据（运行时生成）
├── config.json            # 配置文件
├── Dockerfile
├── docker-compose.yml
└── README.md
```

## 🔒 校验规则

- 同一「姓名 + 部门」不可重复发放
- 专属码全局唯一（自动去重生成）
- 登记时校验：专属码存在、未过期、姓名匹配、未重复登记
- 专属码自发放起 `code_valid_days` 天内有效

## 📝 来源

复刻自钉钉文档《圣诞宣发帖·下午茶兑换活动方案（终稿）》，按「独立部署、零依赖」目标重构。
