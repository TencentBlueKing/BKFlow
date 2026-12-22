### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Get tag reference counts

### Common authentication parameters

| Parameter | Type | Required | Description |
| --- | --- | --- | --- |
| bk_app_code | string | Yes | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_app_secret | string | Yes | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

#### Endpoint parameters

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| label_ids | string | Yes | Comma-separated tag IDs, such as `1,2,3` |

### Notes

- For a root `label_id` with children, its reference count is the sum of the counts for **all child tags**.
- Task reference counts come from the task module.

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "label_ids": "1,2,3"
}
```

### Response example

```json
{
    "result": true,
    "data": {
        "1": {
            "template_count": 2,
            "task_count": 5
        },
        "2": {
            "template_count": 0,
            "task_count": 1
        }
    },
    "code": 0
}
```

### Response parameters

| Field | Type | Description |
| --- | --- | --- |
| result | bool | Operation result: true for success, false for failure |
| code | int | Response code: 0 for success, any other value for failure |
| message | string | Error message |
| data | dict | Response data, keyed by label_id strings |

#### data[label_id]

| Field | Type | Description |
| --- | --- | --- |
| template_count | int | Template reference count |
| task_count | int | Task reference count |
