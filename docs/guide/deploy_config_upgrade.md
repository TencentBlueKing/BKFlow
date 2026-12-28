# 部署配置升级说明

本文说明模块间调用、回调相关配置在部署时的注入方式及发布前检查。升级前请先按下文完成配置，否则发布检查会在迁移前停止。

## 环境变量注入

`app_desc.yaml` 不再携带模块间调用与回调相关的取值，请在部署环境中显式配置：

| 模块 | 环境变量 | 说明 |
|------|----------|------|
| default（接口模块） | `APP_INTERNAL_TOKEN` | 接口模块的内部调用 token |
| default（接口模块） | `DEFAULT_ENGINE_APP_INTERNAL_TOKEN` | 与 default-engine 的 `APP_INTERNAL_TOKEN` 保持一致，不超过 32 个字符 |
| default-engine | `APP_INTERNAL_TOKEN` | 引擎模块的内部调用 token，不超过 32 个字符 |
| default-engine | `INTERFACE_APP_INTERNAL_TOKEN` | 与接口模块的 `APP_INTERNAL_TOKEN` 保持一致 |
| 两个模块 | `BKFLOW_DEFAULT_CALLBACK_KEY` | 两个模块使用同一个 Fernet 密钥 |

取值生成方式：

```bash
# 内部调用 token（32 个字符）
python -c "import uuid; print(uuid.uuid4().hex)"
# 回调密钥（仅首次部署时生成）
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

独立部署的其他引擎模块，同样需要配置各自的 `APP_INTERNAL_TOKEN`、`INTERFACE_APP_INTERNAL_TOKEN` 和 `BKFLOW_DEFAULT_CALLBACK_KEY`。

## 升级已有环境

- 升级前将原环境实际使用的回调密钥显式配置到所有模块的 `BKFLOW_DEFAULT_CALLBACK_KEY`，无需开启兼容开关。若原密钥来自公开部署文件，请在存量回调完成后尽快轮换。
- 如模块间调用 token 沿用了旧版本部署描述中的默认值，请在升级时替换为新生成的值。
- 重新部署不会修改已登记的默认引擎模块记录。更换 default-engine 的 token 时，需要同时更新环境变量，并将 `ModuleInfo(space_id=0).token` 修改为相同的值，否则接口模块调用引擎会失败。
- 更换回调密钥后，已发出且尚未回调的链接将无法解密，建议在没有等待回调节点的时间窗口内操作。
- 如需分步更换模块间调用 token，可临时设置 `BKFLOW_ALLOW_LEGACY_DEPLOY_SECRETS=1` 作为过渡，升级完成后请更换配置并移除该开关。开启后仍须显式配置有效的回调密钥。

## 发布前检查

`bin/pre_release.sh` 会在执行迁移前检查上述配置是否完整、格式是否有效。检查失败时不会修改数据库，错误信息只列出缺失的配置项名称，不输出取值。`RUN_MODE=DEVELOP` 的本地开发环境跳过该检查。

## 其他配置项

- `APP_INTERNAL_VALIDATION_SKIP`、`SKIP_APIGW_CHECK`：仅 `1`、`true`、`yes`、`on`（不区分大小写）表示开启，其他取值表示关闭。这两项仅用于本地开发或测试，生产环境请保持关闭。
- `BK_APIGW_NETLOC_PATTERN`：自定义时，请确认正则只描述主机名，不含端口与路径。
- `BKAPP_SKIP_OUTBOUND_SSL_VERIFY`：默认关闭（即所有出站 HTTP/HTTPS 请求默认开启 TLS 证书校验 `verify=True`，可通过标准环境变量 `REQUESTS_CA_BUNDLE` 指定内网可信根证书）；私有化自签证书环境如需跳过校验，可显式设为 `1`（Webhook 验证还可单独通过 `BKAPP_WEBHOOK_VERIFY_SSL` 控制）。
- `BKFLOW_CREDENTIAL_CIPHER`：默认使用 `SM4`（SM4-GCM 随机 Nonce）写入新凭证，读取时自动兼容历史 AES 密文；如需在分步升级期间继续写入旧格式，可显式配置 `BKFLOW_CREDENTIAL_CIPHER=AES`。
- 部署于内网且有特殊网络要求时，请按实际环境调整出站请求相关配置项。
