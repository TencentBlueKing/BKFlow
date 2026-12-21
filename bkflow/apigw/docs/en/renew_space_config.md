### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

### Resource description

Update and replace space configuration

### Common authentication parameters
| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

#### Endpoint parameters

| Field     | Type   | Required | Description   |
|--------|------|----|------|
| config | json | Yes  | Space configuration |

#### Space settings
| Field                          | Type     | Required | Description                                                          |
|-----------------------------|--------|----|-------------------------------------------------------------|
| space_plugin_config         | json   | No  | Space plugin configuration                                                      |
| token_expiration            | string | No  | Token lifetime; default: 1 hour                                             |
| token_auto_renewal          | string | No  | Whether tokens renew automatically (default: enabled). Tokens renew during user operations to prevent expiration during use. |
| callback_hooks              | json   | No  | Callback configuration; prefer apply_webhook_configs                    |
| uniform_api                 | json   | No  | Uniform API configuration                                                     |
| api_gateway_credential_name | json   | No  | Default gateway credential name                                                 |
| superusers                  | json   | No  | Space administrator list; default: []                                              |
| canvas_mode                 | string | No  | Canvas layout: "horizontal" or "vertical"; default: horizontal            |

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "config": {
        "token_auto_renewal": "true"
    }
}
```

### Response example

```json
{
    "result": true,
    "data": {
        "space_id": 2,
        "config": [
            {
                "key": "token_auto_renewal",
                "value": "true"
            },
            {
                "key": "token_expiration",
                "value": "1h"
            }
        ]
    },
    "code": 0,
    "trace_id": "ecb0dd8707194245a5a88b7f0e3b3c16"
}
```

### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | int    | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict   | Current space configuration details            |

#### data[item]

| Field       | Type   | Description     |
|----------|------|--------|
| space_id | int  | Space ID   |
| config   | list | Space configuration list |
