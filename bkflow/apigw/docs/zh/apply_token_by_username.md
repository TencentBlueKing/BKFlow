### 资源描述

接入应用为指定用户申请 BKFlow 资源访问 Token。

普通用户本人申请仍使用 `/space/{space_id}/apply_token/`；本接口用于调用方需要显式指定
票据被授权用户的场景。

### 安全约束

- 调用方必须通过网关应用认证、用户认证和接口资源权限校验。
- 调用应用必须绑定目标空间，并拥有本接口的网关资源权限。
- 请求体中的 `username` 是本次票据的被授权用户，不是操作人；操作人由网关 JWT 提供并写入调用日志。
- 调用方后端必须先完成自己的业务权限检查，不能把浏览器提交的任意 `username`、`grants` 直接转发。
- 目标用户仍须能以该用户名登录 BKFlow，页面请求中的 `BKFLOW-TOKEN` 会和实际登录用户再次校验。

### 请求参数

路径参数：

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| space_id | integer | 是 | BKFlow 空间 ID |

请求体支持旧单项格式和组合 `grants` 格式，并额外要求 `username`。

旧单项格式：

```json
{
  "username": "product",
  "resource_type": "TASK",
  "resource_id": "142",
  "permission_type": "VIEW"
}
```

组合格式：

```json
{
  "username": "product",
  "grants": [
    {"resource_type": "TASK", "resource_id": "142", "permission_type": "VIEW"},
    {"resource_type": "TEMPLATE", "resource_id": "88", "permission_type": "VIEW"}
  ]
}
```

`username` 长度为 1～32，允许字母、数字、下划线、点、`@`、`+` 和 `-`。

### 返回结果

```json
{
  "result": true,
  "data": {
    "space_id": 1,
    "user": "product",
    "token": "<BKFLOW_TOKEN>",
    "resource_type": "TASK",
    "resource_id": "142",
    "expired_time": "2026-11-26T12:00:00Z"
  },
  "code": 0
}
```

组合格式的 `data` 返回 `grants`，不返回顶层 `resource_type` 和 `resource_id`。

应用认证、用户认证、资源权限或空间绑定校验失败时返回 HTTP 403；参数和资源校验失败沿用
`apply_token` 的错误包装。

### 网关配置

资源路径：`POST /space/{space_id}/apply_token_by_username/`

需要为调用应用开通本资源权限。调用应用还必须绑定目标空间。
