### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Batch get task statuses

### Common authentication parameters
| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

#### Endpoint parameters
| Field       | Type        | Required | Description            |
|----------|-----------|----|---------------|
| task_ids | list[int] | Yes  | List of task IDs to query |


### Request example
```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "task_ids": [1, 2, 3, 4]
}
```


### Response example

```json
{
    "result": true,
    "data": {
        "3": {
            "state": "FINISHED"
        },
        "2": {
            "state": "FINISHED"
        },
        "1": {
            "state": "FINISHED"
        }
    },
    "code": "0",
    "message": ""
}
```
### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | int    | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict   | Response data                  |

#### data[item]

| Field              | Type     | Description        |
|-----------------|--------|-----------|
| id              | string | Task instance ID    |
| state           | string | Task status      |
