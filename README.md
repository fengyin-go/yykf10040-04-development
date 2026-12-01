# 施工作业日志台

施工员、监理和项目经理协同填报每日作业日志、核对工序验收、追踪材料进场与设备调度。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 作业日志 | `daily_log` | 日志 | 施工日期、施工部位、作业内容 |
| 材料进场 | `material_in` | 材料进场 | 材料名称、规格型号、进场数量 |
| 设备调度 | `equipment` | 设备 | 设备名称、设备型号、调度时间 |
| 工序验收 | `inspection` | 工序验收 | 工序名称、验收日期、验收结果 |
| 安全检查 | `safety` | 安全检查 | 检查日期、检查部位、隐患描述 |
| 班组登记 | `worker` | 班组 | 班组名称、值班日期、出勤人数 |
| 砼浇筑记录 | `concrete` | 砼浇筑 | 浇筑部位、浇筑方量、配合比编号 |
| 钢筋验收 | `rebar` | 钢筋验收 | 验收部位、规格等级、绑扎间距 |
| 模板拆除 | `formwork` | 模板拆除 | 拆除部位、浇筑日期、养护天数 |
| 检测报告 | `test_report` | 检测报告 | 报告编号、检测项目、检测结果 |
| 变更签证 | `change_order` | 变更签证 | 变更内容、变更原因、工程量增减 |
| 气象观测 | `weather_log` | 气象观测 | 观测时间、温度读数、风速等级 |
| 余料退场 | `material_out` | 余料退场 | 材料名称、退场数量、退场原因 |
| 节点计划 | `milestone` | 节点计划 | 节点名称、计划日期、实际日期 |
| 现场影像 | `photo_log` | 现场影像 | 拍摄日期、拍摄部位、影像描述 |
| 分包管理 | `subcontractor` | 分包管理 | 分包单位、承包范围、进场日期 |
| 工器具领用 | `tooling` | 工器具 | 工具名称、规格型号、领用数量 |
| 止水节点 | `water_stop` | 止水节点 | 节点部位、止水材料、施工日期 |
| 整改记录 | `rectify` | 整改记录 | 整改事项、责任班组、整改期限 |
| 竣工移交 | `completion` | 竣工移交 | 移交项目、移交日期、接收单位 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 浇筑送检核销（按方量 + 配合比核销试块）

`砼浇筑记录` 与 `检测报告` 之上新增了一套独立的送检核销领域，入口为前端导航
**「浇筑送检核销」**（路由 `/pour-inspection`），后端路由前缀 `/api/pour-inspection`，
领域规则集中在 `backend/app/services/pour_domain.py`，事务与模块同步在
`backend/app/services/pour_inspection.py`。

### 业务规则

- 送检组数按**当前浇筑方量**阈值办理：`浇筑方量 < 50` 需 **1 组**；`≥ 50`（含 50）需 **2 组**（49→1、50→2）。
- 试块只能抵扣**同一浇筑编号 + 同一配合比**的名额；试块编号全局唯一，一支试块编号不能抵两组、不能重复登记。
- 已登记/已受理/待签发的试块属于**在办占位**，占用名额但**不计合格**；只有「合格已签发」且编号独立的组计入实际合格数。
- 「不合格已签发」释放所占名额；补送时名额已满会生成`等待名额`申请，释放后由另一位送检人`续领`。
- 部位交付（`POST /api/pour-inspection/pours/{id}/deliver`，以及砼浇筑通用动作`确认浇筑`/`办理交付`）
  必须满足当前（浇筑编号, 配合比, 方量阈值）下要求的各组都有不同试块编号的合格签发结论，否则返回 `ok:false` 与缺口原因。
- 签发结论按试块组幂等：重复提交同一结论只记流水、不重复计数；检测报告通用接口按`报告编号`/`试块编号`
  匹配到在办组时也会驱动同一签发流程。
- 浇筑单更正方量/配合比后重算规则；更正前同编号旧配比试块保留原结论（可继续签发），但列入`notices`，不抵扣新交付。
- 核销状态自动同步回通用 `concrete`（砼浇筑待办附注/状态）与 `test_report`（每份签发一条报告）集合。

### 主要接口

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/pour-inspection/meta`、`GET /api/pour-inspection/rule?volume=49` | 规则常量与阈值核对 |
| `GET /api/pour-inspection/overview` | 全部浇筑单凭据、试块组、待领申请、流水与统计 |
| `POST /api/pour-inspection/pours` | 登记浇筑单（如 P32 / 48 / M1）并生成欠件凭据 `QZ-P32` |
| `POST /api/pour-inspection/pours/{id}/correct` | 更正方量/配合比（保留更正历史，重算组数） |
| `GET /api/pour-inspection/pours/{id}/credential` | 欠件凭据快照：要求/合格/在办/不合格/还能派/缺合格 |
| `POST /api/pour-inspection/blocks` | 送检登记一组试块（名额与编号唯一性校验） |
| `POST /api/pour-inspection/blocks/{id}/receive` | 试验室接收实物 → 已受理 |
| `POST /api/pour-inspection/blocks/{id}/issue` | 提交签发结论 `{result:"合格"\|"不合格"}`（幂等，同步检测报告） |
| `POST /api/pour-inspection/pours/{id}/supplements` | 砼浇筑入口：施工员发起补送；名额满则生成等待申请 |
| `POST /api/pour-inspection/requests/{id}/claim` | 另一位送检人续领释放名额 |
| `POST /api/pour-inspection/quota/assess` | 检测报告入口：核对已受理申请是否先占组、还能派几组 |
| `POST /api/pour-inspection/quota/claim` | 检测报告入口：试验员领取新送检名额（同一规则闸门） |
| `POST /api/pour-inspection/pours/{id}/deliver` | 凭欠件凭据办理部位交付（未达标拒绝放行） |

交互式文档见后端启动后的 `http://127.0.0.1:8000/docs`。

### 端到端验收脚本

`backend/scripts/accept_s11.py` 用标准库完整复现任务书场景（49/50 边界、M1 先接收再更正 P32、
两位送检人并发补送抢名额、原 M2 不合格释放后由另一人续领、两份独立 M2 合格交付、
重复提交报告核对不提前放行/不多算），共 65 条断言；脚本会自动起一个使用临时 SQLite 的后端：

```bash
cd backend
.venv/bin/python scripts/accept_s11.py
# 或对已运行的服务（含 vite 代理）执行：
BASE_URL=http://127.0.0.1:8000 .venv/bin/python scripts/accept_s11.py
BASE_URL=http://127.0.0.1:5173 .venv/bin/python scripts/accept_s11.py
```

