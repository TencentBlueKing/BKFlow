### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Validate an a2flow v2 workflow definition

#### Description

Dry-run validation of an a2flow v2 workflow definition. Returns structured validation results without creating a template.

#### HTTP method

POST

#### Request parameters

| Parameter | Type | Required | Description |
|------|------|------|------|
| a2flow | object | Yes | a2flow v2 JSON definition |
| scope_type | string | No | Scope type |
| scope_value | string | No | Scope value |

#### Response parameters

| Parameter | Type | Description |
|------|------|------|
| result | bool | Whether the request succeeded |
| code | int | Error code |
| data.valid | bool | Whether the workflow is valid |
| data.version | string | a2flow version |
| data.node_count | int | Number of nodes |
| data.plugin_codes | array | List of plugin codes used |
| errors | array | List of validation errors |

#### Request example

```bash
curl -X POST 'http://{host}/space/1/validate_a2flow/' \
  -H 'Content-Type: application/json' \
  -d '{"a2flow": {"version": "2.0", "name": "测试", "nodes": [...]}}'
```

#### Successful response example

```json
{
    "result": true,
    "code": 0,
    "data": {
        "valid": true,
        "version": "2.0",
        "node_count": 3,
        "plugin_codes": ["job_fast_execute_script", "bk_notify"]
    }
}
```

#### Failed response example

```json
{
    "result": false,
    "code": 400,
    "errors": [
        {
            "type": "UNKNOWN_PLUGIN",
            "node_id": "n1",
            "field": "code",
            "value": "invalid_plugin",
            "message": "未知的插件 code: invalid_plugin"
        }
    ]
}
```
