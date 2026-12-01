# 和账 · 社区互助时间银行合并服务段

南园邻里团记录志愿取送书与社区物料协作的服务分钟。在纸单上相邻两趟可以汇总，时段互相覆盖时却容易重复写入。不同团支援时，收件人和数量未核实也会误计。服务用同类别工单估计合理时长并标记超界，核签员查实际分钟和收件凭据，再出不含货币的志愿时间声明。

```sh
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl http://127.0.0.1:18662/health
docker compose down -v --remove-orphans
```

网关 18662，FastAPI 19662，PostgreSQL 18162。Python 3.11、FastAPI、scikit-learn、PostgreSQL、Redis 与 Nginx。数据库派发 worker 作业，Redis 保存心跳。OpenAPI 在 `/openapi.json`。本机在 `backend` 安装 requirements 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`PROJECT_ID`，运行 API 和 `python -m core.queue_worker`。默认 `SEED_DEMO=true`。admin、operator、viewer 口令分别为 admin-wangxu-demo、operator-wangxu-demo、viewer-wangxu-demo。管理员录历史与签发，操作员登记完成时段和收件凭据，viewer 读结果。

1. 12 月 15 日为 `MEM-LIN` 登记 `WORK-A` 09:00–09:36、`WORK-B` 09:36–10:12 两趟，各 5 件。
2. worker 按同服务类别和真实参照估算 36 分钟上下，参考组含两笔异常长时。
3. 收件人员 `MEM-SU` 对应的原凭据逐项录入，少件不结分钟。
4. 提议把 09:30 的另一条纳入时发现覆盖两趟，拒绝。
5. 由独立管理员将相邻实证段签在 `TIME-728`，合计 72 分钟。
6. 另一笔 120 分钟超过模型范围，需要填有证据的核签理由才能出单。

模型用 Theil–Sen 同时拟合服务件数和出行距离；每类别不少于 16 条，输入要在支持范围内。只从真实见证段计完整分钟。超出模型参考范围的实际时长需要独立理由。按成员行锁排斥区间重入，并逐段固定估计和凭据。参与者和量测都是虚构。枚举与状态见迁移 010/030/040 与 `domain/settlement_rules.py`。许可证见 LICENSE。

## 估时模型换版

估时模型按服务类别版本化（迁移 040、`domain/modeling.py`）。种子启动时每类用拟合分区建立 1 号基准；参考语料按 `sha256(类别|编码)` 确定性切分，约五分之一为不参与拟合的 holdout 实测样本。

- 管理员收到新参考工时后 `POST /duration-models/{kind}/reviews` 提审候选，作业进入同一队列。
- worker 用拟合分区重拟合候选，并在同一批 holdout 样本上与受理时的基准对比：基准能估的样本候选一个也不能漏（支持域覆盖 100%），且绝对误差中位数严格下降，两项同时满足才换版。
- 候选可并发评审；一旦基准被某候选替换，其余在途评审一律置 `superseded` 作废。同一候选语料只能提审一次（唯一约束），已出结论的评审不可重试；仅 `failed`/中断的评审可 `POST /model-reviews/{id}/retry`，同一候选最多生效一次。
- 评审期间估时照收：估时作业在入队时快照当时基准的 `model_id`，worker 按受理时的版本计算，换版不影响在途作业。
- `GET /estimates/{id}` 返回 `model_id`、`model_version`、`model_status`，估时载荷内也带 `model_version`。
- 评审状态：`queued → running → promoted | rejected | failed | superseded`，决策指标（覆盖数、两侧中位数、漏估样本、原因）存于 `model_reviews.metrics`。
