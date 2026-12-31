# 全租户空间归属迁移

本文适用于已有 single 空间的部署。以下命令在对应模块的运行环境中执行。示例以标识为 `default` 的引擎为例，替换为实际引擎代码，并为每个引擎选择不同的映射文件名。

## 准备

1. 备份 Interface、各 Engine 和共享统计库，先在恢复的副本上演练。保持 `BKAPP_ENABLE_GLOBAL_TENANT_SPACE_CREATE=false`。本轮迁移允许历史租户列为空。
2. 在对应数据库运行扩展迁移，再升级所有写入进程。独立统计库按部署配置执行 `python manage.py migrate statistics --database statistics`。核对 `statistics.0004` 和 `permission.0009` 已应用。不同引擎的任务号可以相同，统计表依赖稳定且唯一的引擎代码。核对 `BKFLOW_MODULE_CODE`、Interface 的 ModuleInfo 路由和内部认证配置。同一引擎的多个路由应使用同一份认证配置。
3. 核实存量空间的模式和归属，尤其是空模式、软删除、旧路由和曾迁移过的空间。只有明确的 single 空间可推导唯一租户。global 固定归属 system，任务和流程按自身归属处理。禁止统一给 global 下的资源补 system。
4. 停止创建、编辑和签发，暂停定时触发、统计采集与清理。保留历史明细。兼容窗口按需启用 `BKAPP_ENABLE_LEGACY_SINGLE_TOKEN_COMPAT`，仅用于旧 single 的 SQL NULL 票据。

## 导出映射并回填

在 Interface 上预演并核实计数。确认后执行写入，导出每台引擎的清单。命令拒绝覆盖已有清单。

```bash
python manage.py backfill_tenant_attribution --module interface
python manage.py backfill_tenant_attribution --module interface --apply
python manage.py backfill_tenant_attribution --module interface --export-engine default --mapping default.json
```

清单按空间显式路由优先、默认路由兜底生成。它包含已核实的 single 归属、global 空间 ID 和目标引擎标识。签名用于核实来源，内容未加密。通过受控渠道交给目标引擎，路由、认证配置或空间发生变化时重新导出。不要提交清单、原始票据或认证配置。

在每个 Engine 上分别执行以下命令。手工 JSON 映射仅供 Engine 预演。旧命令 `backfill_tenant_ids` 在 Engine 上写入时也要求签名清单。

```bash
python manage.py backfill_tenant_attribution --module engine --mapping default.json
python manage.py backfill_tenant_attribution --module engine --mapping default.json --apply
```

- 逐项处理 `conflicts`、`statistics_conflicts`、`periodic_conflicts` 和 `global_or_unknown_skipped`。核对任务、周期配置、模板和节点明细。引擎标识为空、来源缺失或空间冲突时先还原依据。
- 只有未过期、授权明细完整、可以确认 single 归属的 SQL NULL 票据才会补写租户。空串、空白、冲突或无法确认来源的票据在写入时失效。清理前，命令在同一事务中将票据摘要、原归属、用户、授权明细和原因保存到 `InvalidatedTokenRecord`。按审计数据限制访问及保留时间。失效票据需重新申请。
- 普通回填按批次提交，可重跑。数值主键与票据游标分别使用 `--start-id` 和 `--start-token-id`，不要将原始票据放入共享日志。预演仅报告计划，不构成验收。

## 历史汇总

先完成每台引擎的明细回填，再在连接对应统计库的 Interface 上执行。大范围重建使用单个统计库事务，提前评估锁等待和事务空间。汇总可能比明细保留更久，有缺口时从备份恢复明细。

```bash
python manage.py backfill_tenant_attribution --module interface --reset-unattributed-summaries
python manage.py backfill_tenant_attribution --module interface --reset-unattributed-summaries --apply
```

预演检查原始统计量及明细覆盖。写入时按原有日期、周期和维度重新聚合，在核对租户、任务、节点和插件计数后再删除对应空归属行。任何周期失败都会回滚此次汇总替换。此前已提交的明细批次独立保留。遇到计数差异应核查历史保留期、迁移路由或旧的月份边界，不能手动删除旧汇总来通过核验。

需要补生成汇总时，执行 `python manage.py backfill_statistics --type summary`。不指定范围时使用明细和历史汇总覆盖的首尾日期。可用 `--date-start 2024-02-01 --date-end 2024-02-29` 指定包含首尾的日期范围。会计算日报、插件日统计、周一开始的自然周和自然月。异常时返回非零退出码。普通重算不能替代空归属行的核对和替换。

## 验收

重新预演并确认零新增写入、零冲突、零跳过，核对各租户历史统计。关闭所有模块的 `BKAPP_ENABLE_LEGACY_SINGLE_TOKEN_COMPAT` 并重启使其生效。保持停写，在 Interface 及每台 Engine 分别执行无游标的只读核验。

```bash
python manage.py backfill_tenant_attribution --module interface --verify-ready
python manage.py backfill_tenant_attribution --module engine --mapping default.json --verify-ready
```

每次 READY 只代表本模块及其可见统计库通过检查。所有引擎都通过且业务对账完成后，才能另行评审生成非空约束迁移。若需要回退，在同一统计库里已经出现跨引擎同号任务后不能直接恢复旧的单列唯一键。

启用 global 创建前，在实际部署验证 PaaS 应用标识、网关原始已认证字段、iframe 和多引擎的事件及通知。本人使用 `apply_token`，普通任务接口的操作人仍须与认证用户一致。

启用应用代申请时，分别核对调用应用访问 BKFlow `apply_token_by_app` 的授权、BKFlow 服务应用访问 bk-user `retrieve_user` 的授权，以及目标租户下的目录查询结果。仅为请求租户中身份一致且已启用的用户签发或复用票据。用户目录不可用时拒绝代申请。详见[应用代申请接口](../../bkflow/apigw/docs/zh/apply_token_by_app.md)。
