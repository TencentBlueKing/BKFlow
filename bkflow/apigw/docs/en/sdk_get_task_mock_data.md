### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Get task mock data (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter         | Type   | Required | Description                                                       |
|--------------|--------|----|------------------------------------------------------------|
| BKFLOW-TOKEN | string | Yes  | Access token obtained from `/space/{space_id}/apply_token/`. This token verifies the user's permission to view the specified task. |

### Path parameters

| Field     | Type     | Required | Description   |
|--------|--------|----|------|
| task_id | string | Yes  | Task ID |

### Endpoint parameters

None

### Request example

```
GET /sdk/task/get_task_mock_data/{task_id}/
```

### Response example

```json
{
    "result": true,
    "data": {
        "taskflow_id": 123,
        "nodes": [
            {
                "node_id": "node1",
                "data": {
                    "input1": "value1",
                    "input2": "value2"
                },
                "is_default": false
            }
        ]
    },
    "message": "",
    "code": "0"
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | string | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict   | Response data                  |

#### Data fields

| Field          | Type     | Description                    |
|-------------|--------|-----------------------|
| taskflow_id | int    | Task workflow ID                |
| nodes       | list   | Mock node data list             |

#### data.nodes[item] fields

| Field         | Type     | Description                    |
|------------|--------|-----------------------|
| node_id    | string | Node ID                  |
| data       | dict   | Node mock data              |
| is_default | bool   | Whether this is the default mock data            |
