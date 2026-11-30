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

模型用 Theil–Sen 同时拟合服务件数和出行距离；每类别不少于 16 条，输入要在支持范围内。只从真实见证段计完整分钟。超出模型参考范围的实际时长需要独立理由。按成员行锁排斥区间重入，并逐段固定估计和凭据。参与者和量测都是虚构。枚举与状态见迁移 010/030 与 `domain/settlement_rules.py`。许可证见 LICENSE。
