### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Get the tag tree

### Common authentication parameters

| Parameter | Type | Required | Description |
| --- | --- | --- | --- |
| bk_app_code | string | Yes | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_app_secret | string | Yes | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### Path parameters:

| Field | Type | Required | Description |
|------------|-------|----------|--------|
| space_id   | int   | YES      | Space ID   |

#### Interface parameters

| Field | Type | Required | Description |
|-----------|------|----------|------|
| node_ids  | list | YES      | Node ID |
| task_id   | int  | YES      | Task ID |

### Response example

```json
{
    "result": true,
    "data": [
        {
            "n9ed147b84563b70a9487704a482a365": [
                {
                    "_result": true,
                    "_loop": 3,
                    "_inner_loop": 3
                }
            ]
        }
    ],
    "code": "0",
    "message": ""
}
```

### Description of returned result parameters

| Field   | Type     | Description                                                                                    |
|---------|----------|------------------------------------------------------------------------------------------------|
| result  | bool     | Returns the result: true for success, false for failure.                                       |
| code    | string   | Return code: 0 indicates success, while other values indicate failure.                         |
| message | string   | error message                                                                                  |
| data    | list     | Node outputs, where the node ID is the key and the value is the list of outputs for that node. |

