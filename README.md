# 缆幕展陈·悬挂织幕张力预调

为缩比展幕找到能达到目标垂量的台架档位，生成逐档试调卡。

缆幕展陈打样组 · 6 人，每周为室内装置制作小型织幕台架标样。美术组交尺幅和目标垂量，台架工按过往的力计和垂尺读数逐幅试，遇到限力夹具就缩短试样跨距重挂。

- 张力增加后的垂量下降先快后慢，线性外推会跳过低力可用档。
- 不同张力上限的台架共用试单，容易把不可操作的档位发给试条工。
- 只有目标垂量没有逐档停止口径，工人之间重测结果难比较。

**上游** 接收缩比标样的跨度、面密度、卷边、布种、实测张力与垂量及待调目标和台架限力。

**下游** 台架工按试调卡至多升到建议档，逐档回报实测张力与垂量；实测垂量进入目标带即停。改跨与补曲线样件转美术组。

## 业务接口

| 模块 | 接口 |
|---|---|
| 台架张力批 | `GET /api/datasets` 查询，`POST /api/datasets` 按内容哈希登记 CSV |
| 织幕预调单 | `POST /api/runs` 提交异步计算，`GET /api/runs/{id}` 读取状态、结果和指标 |
| 台架读数 | `POST /api/readings` 报送逐档实测，自动排一份修正计算；`GET /api/datasets/{id}/readings` 读取读数与历次计算 |
| 试调张力档 | `GET /api/domain/curtain-trial/{run_id}` 提供下游结构化数据，`GET /api/runs/{id}/csv` 导出明细 |
| 当前试调结论 | `GET /api/datasets/{id}/trial` 返回最新已出结论的试调卡、修正依据与用过的读数 |
| 试条试调卡 | `POST /api/runs/{id}/review` 复核签发，`GET /api/runs/{id}/handoff.csv` 导出已签发项目 |
| 审计 | `GET /api/audit` 读取导入、计算、签发、退回记录 |

## 模型与输入

**三次 B 样条变换、岭回归与张力档位反求**

对台架实测张力做 6 个等距节点的三次 B 样条展开，拼入跨度、布重、卷边与布种编码。以训练集标准化和 α=0.15 的岭回归估算垂量。独立留出比较相同条件下的线性张力基线，并取绝对残差 P90。待调扫描台架限值和训练范围内每 0.5 N 一档，取预测垂量上下各加 P90 后仍落入目标带的最小档位。

**台架读数修正**

台架工每试一档就把实测张力与垂量报回 `POST /api/readings`，系统用该幅标样已试各档的实测残差中位数修正预测，再按同一口径给出高于已试最高档、且不超原卡台架上限的下一档建议：

- 读数少时仍给剩余各档的预测范围（预测值 ± 留出 P90 ± 单条读数的不确定量），只有整段范围落在目标带内才给建议档。
- 已试档的实测垂量一旦落入目标带即判 `实测达标`，停止升档并撤下该卡。
- 乱序补报的早档读数同样参与估计；已试最高档按全部有效读数取最大值，不会因报送顺序倒退。
- 两人同时报同一档、数值相差超过 1 mm 时判 `暂停给档`，该档读数暂不参与估计，待复测确认（多数一致）后再算。
- 超过该标样台架上限、或超出训练张力范围的读数会被拒收/忽略，不用于外推。

| CSV 字段 | 含义 | 格式 |
|---|---|---|
| `sample_id` | 台架标样编号 | text |
| `split` | 记录用途 | 训练 / 留出 / 待调 |
| `exhibit` | 幕条标样 | text |
| `fabric` | 布种 | 细绢 / 仿麻 / 短绒 |
| `span_cm` | 横向跨度（cm） | 15–120 |
| `cloth_g_m2` | 布重（g/m²） | 40–500 |
| `edge_fold_cm` | 卷边尺寸（cm） | 0–12 |
| `trial_tension_n` | 实测张力（N） | 1–25 · 可空 |
| `measured_drop_mm` | 垂尺垂量（mm） | 1–120 · 可空 |
| `target_drop_mm` | 美术目标垂量（mm） | 3–100 · 可空 |
| `rack_limit_n` | 缩比台架限张力（N） | 1–25 · 可空 |

读数批 CSV 为 `sample_id,tension_n,measured_drop_mm` 三列，可含同一标样的多档、多次读数。报送后自动按该数据版本排队一次修正计算，结果与新卡从返回的 `conclusion_url` 读取。

运行参数 `drop_tolerance_mm` 默认 2，范围 0.5–8。目标值两侧允许的偏差，须同时容纳留出误差 P90。

数据不足或输入口径不成立时，任务返回 `failed` 及诊断信息。演示使用固定种子；可用数据版本 SHA-256、运行参数与依赖版本复现。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:19521/healthz
```

API `http://127.0.0.1:19521`，OpenAPI 入口 `/docs`，数据库端口 `18021`（loopback）。
网关、FastAPI、计算 worker、MySQL 8、Redis 均由 Compose 管理。SQLAlchemy 负责持久化，scikit-learn/NumPy 与 SciPy 用于计算。

默认演示账号的邮箱为 `analyst@demo.local`、`reviewer@demo.local` 和 `viewer@demo.local`，统一密码 `Yangfan-demo-2026`。

| 角色 | 权限 |
|---|---|
| 分析员 `analyst` | 导入 CSV、提交计算、读取结果与导出 |
| 复核员 `reviewer` | 检查业务结果、签发或退回复核 |
| 观察员 `viewer` | 读取数据、计算、交接与审计，报送台架读数 |

任一已登录账号都可报送台架读数（台架工使用观察员账号）；报送会按该数据版本自动排队一次修正计算。

```bash
curl -fsS http://127.0.0.1:19521/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"analyst@demo.local","password":"Yangfan-demo-2026"}'
```

携带返回的 `token`，以 `Authorization: Bearer <token>` 访问业务接口。

## 演示班次

种子数据 `缆幕_缩比挂样织条_2026-11-29.csv` 的文件可从数据版本接口导出。

1. 09:00 台架工导出缆幕_缩比挂样织条_2026-11-29.csv。
2. 09:05 分析员核收 112 条训练、36 条留出、5 幅待调。
3. 09:15 输入 2 mm 目标公差，提交试调计算。
4. 09:20 检查留出误差与线性张力基线。
5. 09:30 将背投厚幕转缩跨，折返长跨转补做标样曲线。
6. 09:40 签发回廊细绢，台架工逐档测量，每档回报读数后再取下一档建议；实测进入目标带即停。

## 维护

- 在容器内重播 seed，执行 `docker compose exec -T backend python -m scripts.seed_demo`。同内容只登记一次。
- 读数修正口径的离线自检：`docker compose exec -T backend python -m scripts.check_trial_feedback`（不连库，纯业务层）。
- 本地开发可安装 `backend/requirements.txt`，进入 `backend/` 后为 API 与 worker 设置相同的数据库和 Redis 连接，再分别运行 `uvicorn src.main:app` 和 `python -m src.worker`。
- `backend/src/business` 存放数据生成、核心算法和业务交接（`calibration.py` 为台架读数修正），`models/routes/services` 管理存储、认证、任务和复核，`scripts/seed_demo.py` 与 `migrations` 负责初始化。
- `BACKEND_PORT`、`DB_PORT` 控制本机端口，`SEED_DEMO` 控制启动演示数据，`DB_PASSWORD` 和 `JWT_SECRET` 配置连接与签名。部署时使用独立签名密钥及数据库密码，并关闭演示数据。
- `Role`、`Stage`、`Decision` 位于 `src/constants/workflow.py`，用于 JWT、运行响应和复核接口。
- 停止本项目用 `docker compose down`，保留数据库与计算产物命名卷。

本项目采用 MIT 许可，详见 LICENSE。
