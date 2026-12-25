### Tenant access constraints

When multi-tenancy is enabled, an all-tenant application must specify the request tenant through `X-Bk-Tenant-Id`. A single-tenant application may omit this header and use the authenticated application tenant in the JWT; any explicit header must match it. The request tenant must match the tenant of the resource's space. An all-tenant application must create separate spaces for each tenant. Existing application-to-space/template bindings still apply. If the JWT contains an authenticated user, that user's tenant must also match. Missing or mismatched tenant information causes the request to be rejected.

Application-authenticated endpoints do not require an additional user identity. SDK user-authenticated endpoints still require an authenticated user; platform administrators and space administrators cannot cross tenant boundaries. Disabling multi-tenancy preserves single-tenant behavior.

### Resource description

Create a workflow (SDK endpoint)

### Common authentication parameters

| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### Permissions

The user must be a system superuser or a superuser of the specified space. **BKFLOW-TOKEN is not required**.

### Path parameters

| Field      | Type     | Required | Description   |
|---------|--------|----|------|
| space_id | string | Yes  | Space ID |

### Endpoint parameters

| Field            | Type     | Required | Description               |
|---------------|--------|----|------------------|
| name          | string | Yes  | Template name             |
| desc          | string | No  | Template description             |
| notify_config | json   | No  | Notification settings             |
| scope_type    | string | No  | Template scope type           |
| scope_value   | string | No  | Template scope value            |
| source        | string | No  | Template source (custom field supplied by the space integrator) |
| extra_info    | dict   | No  | Additional template information           |
| label_ids     | list   | No  | List of tag IDs |

### Request example

```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "name": "新流程",
    "desc": "流程描述",
    "label_ids": [1, 2, 3]
}
```

### Response example

```json
{
    "result": true,
    "data": {
        "id": 4,
        "space_id": 2,
        "name": "新流程",
        "desc": "流程描述",
        "notify_config": {},
        "scope_type": null,
        "scope_value": null,
        "pipeline_tree": {},
        "source": null,
        "version": "",
        "is_enabled": true,
        "extra_info": {}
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

See the data field descriptions in `sdk_fetch_template.md`.

### Save blocking (newly added disabled plugins)

When creating a workflow that uses disabled plugins, this endpoint returns `result=false` (HTTP 200) with the full block list in `data`:

```json
{
    "result": false,
    "data": {
        "detail": ["New disabled plugins were added to the workflow; remove or replace them before saving"],
        "blocked_nodes": [
            {
                "plugin_type": "builtin",
                "source_key": "builtin",
                "plugin_code": "bk_wecom_robot",
                "plugin_name": "WeCom Robot",
                "node_id": "n_123",
                "node_name": "Alert node",
                "reason": "Migrated to the Send Notification plugin",
                "replace_plugin": {
                    "plugin_type": "builtin", "source_key": "builtin",
                    "plugin_code": "bk_notify", "plugin_name": "Send Notification"
                }
            }
        ]
    },
    "code": 500,
    "message": "[ErrorDetail(string='New disabled plugins were added to the workflow; remove or replace them before saving', code='invalid')]"
}
```

| Field | Description |
|---------|------|
| `data.detail` | Array of notice text |
| `data.blocked_nodes[].plugin_name` | Plugin display name |
| `data.blocked_nodes[].node_id` / `node_name` | Node using the plugin; `node_id` is used for canvas highlighting |
| `data.blocked_nodes[].reason` | Disable reason; empty string if the admin provided none |
| `data.blocked_nodes[].replace_plugin` | Suggested replacement (with the `plugin_name` display name), null if none |
| `plugin_type` / `source_key` / `plugin_code` | Plugin identity triple; `source_key` uses the external "source id" convention (builtin/bk_plugin return their own type name, api returns the source key) |

A new workflow has no baseline, so every node referencing a disabled plugin is blocked. It only applies to spaces that completed plugin catalog migration.

> The update-template endpoint (`sdk_update_template`) has the same blocking behavior, with the response shape `data.pipeline_tree.detail` and `data.pipeline_tree.blocked_nodes` (one extra `pipeline_tree` level compared with this endpoint).
