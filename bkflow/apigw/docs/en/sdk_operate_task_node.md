### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Operate on a task node (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter         | Type   | Required | Description                                                       |
|--------------|--------|----|------------------------------------------------------------|
| BKFLOW-TOKEN | string | Yes  | Access token obtained from `/space/{space_id}/apply_token/`. This token verifies the user's permission to operate on the specified task node. |

### Path parameters

| Field      | Type     | Required | Description       |
|---------|--------|----|----------|
| task_id | string | Yes  | Task ID     |
| node_id | string | Yes  | Node ID     |
| operation | string | Yes | Operation type    |

### operation parameter

Supported operations:

- `retry`: retry the node
- `skip`: skip the node
- `callback`: open plugin callback node
- `forced_fail`: force fail the node
- `skip_exg`: skip an exclusive gateway node
- `skip_cpg`: skip a converge gateway node

### Permission notes

- Operating an ordinary task node in a `global` space requires the task's `OPERATE` permission (a TASK OPERATE grant via `BKFLOW-TOKEN`); a VIEW-only grant cannot operate nodes.
- The `MOCK` permission can operate ordinary task nodes only in `single` spaces; in a `global` space it is limited to MOCK task nodes and does not automatically authorize ordinary task node operations.
- `single` spaces keep the legacy `MOCK` compatibility.

### Endpoint parameters

| Field      | Type     | Required | Description       |
|---------|--------|----|----------|
| operator | string | No  | Operator; overridden by the server with the authenticated user, callers do not need to specify it |

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx"
}
```

### Response example

```json
{
     "result": true,
     "data": null,
     "message": "success",
     "exc": null,
     "exc_trace": null
}
```

### Response parameters

| Field        | Type       | Description                    |
|-----------|----------|-----------------------|
| result    | bool     | Operation result: true for success, false for failure |
| message   | string   | Error message                  |
| data      | dict     | Response data                  |
| exc       | string   | Exception message                  |
| exc_trace | string   | Exception stack trace              |
