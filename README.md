# 公益导视贴纸残胶复擦分组

栖溪周末公益活动联络站的六人撤展班，负责回收活动导视牌的纯后端工作流。拆掉可移除指示贴后，撤展员抽测微区残胶覆盖、散点和棉布拖滞。按最黏读数派工会遗漏大块薄残胶和细碎斑，整张牌反复复擦又占用交接时间。向复擦工位发布按残留画像分组的微区工单，按可用工位数先覆盖不同板面和代表性工况。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18310/healthz
curl --fail http://127.0.0.1:18310/api/workflow
```

直接访问 API 使用端口 19310，通过网关使用 18310，PostgreSQL 映射至 17810。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `qixi-wayfinding-rework-Q23.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-sticker-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物、补录擦前记录、按排法领单 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要、已发布产物和班次回读 |
| leader | 开班、选定复擦画像 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/wayfinding-adhesive-coupons` 定位 `qixi-wayfinding-rework-Q23.csv`。自有批次通过 `POST /api/wayfinding-adhesive-coupons` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 K-means 聚类 指标 `holdout_silhouette`。门槛为 ≥ 0.46，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18310/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-sticker-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/sign-removal-rework?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

撤展班用面积网格、散点计数和棉布拖滞读数快速检查可重复使用导视板。JSON 样本名为 `qixi-wayfinding-rework-Q23.csv`，包含 9 张板各 20 个微区。分析员跑完残胶画像后由品控员审批，复擦工位按板号和位置领单。

每列用拟合样本标准差缩放，K-means 以平方欧氏距离求质心。固定种子按 ID 划出五分之一留出样本，指标为留出分配的平均轮廓系数。记录最邻近与次邻近距离比，最邻近距离超过拟合分位数门槛或距离比达到 0.80 时转人工确认。重复板位或不足指定聚类数量的不同观测值会使作业失败。

`capacity` 计一次复擦或人工确认的微区额度。候选包含边界测点和有明显残留的微区。依次排序为已分得名额的画像数、板面数、是否需人工复看、覆盖读数，尽量让多个代表工况和板面进入本次工单。复擦后仍由值班员复测板面。

验证可比较容量 0、5 及覆盖全部候选时的积压量，核对同板位输入重复时报错，以及打乱行序后留出指标可复现。

## 复擦班次排擦区

审批通过后，班长（leader）用 `POST /api/shifts` 开班：传入 `run_id`、`capacity`（工位 1–50）和 `selected_profiles`（复擦画像，如 `["R2"]`），可选 `zone_size`、`zone_step`（默认 6、3；步长不超过尺寸，故相邻擦区交叠）。开班把发布批次的观测按板导入为首批擦前记录：每板一条，含残胶总面积与各微区的覆盖率（取 `residue_area_pct`）、散点和拖滞。

每块导视牌只量到交叠擦区的残胶总面积 `total_residue_area`。微区读数提供散点、拖滞和覆盖率，覆盖率按获批质心和原尺度（运行诊断 `scaling` 中的均值与标准差）判定画像，不再重新拟合。每板的残胶总面积不得超过该板覆盖率之和（覆盖率是各微区残胶的上限），否则读数与全部测量不一致。

- 排擦区用余下工位（`capacity` 减去已领数）挑选擦区，让最坏情况下擦到的目标面积最大。目标面积是选中画像微区覆盖率的并集；最坏情况等于并集减去“覆盖率总和 − 残胶总面积”的余量，即残胶尽量藏进未擦微区时仍保证擦到的面积。每板精确枚举、板间背包合并（组合数超限时退化为贪心，并在 `solver` 字段标注）。
- 已领工单照擦且占工位，已领覆盖不计新收益，新单之间重叠只算一次（按并集计）。
- `POST /api/shifts/{id}/records`（analyst）补录擦前记录：同板新记录整体替换旧记录，入账即重排；无解（总面积超过覆盖率之和）班次转入 `halted` 停发工单，补录恢复一致后自动回到 `open`。
- `POST /api/shifts/{id}/claims`（analyst）按当前排法领单，领单本身不重排。班次停发时领单返回 409。
- 并发补录和领单按确认先后处理：班次行锁串行化，账本序号 `seq` 单调递增。开班、补录、领单都支持 `Idempotency-Key` 去重。
- 回读：`GET /api/shifts/{id}/claims/{claim_id}` 给出领单时的读数和排法快照；`GET /api/shifts/{id}?as_of_seq=N` 查看任一序号时的排法、读数和领单。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `board` | 类别字符串 |
| `position` | 1–200 |
| `residue_area_pct` | 0–100 |
| `speck_count` | 0–100 |
| `cloth_drag_n` | 0.01–15 |

调优字段为 `cluster_count`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
