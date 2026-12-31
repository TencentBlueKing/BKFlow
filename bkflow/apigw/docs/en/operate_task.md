### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

Global spaces require a verified user. The creator or operator must match that user.

Global spaces accept start, pause, resume and revoke. Invalid actions return business code 400. Missing or inaccessible tasks return not_found. Rejection does not dispatch the action or emit a success event. Operations disallowed by the current task state return a sanitized business error (business code 400, `data=null`) without internal engine details.

Failed application, tenant or required user identity checks return HTTP 403.

### Resource description

Task operations

### Common authentication parameters
|   Parameter   |    Type  |  Required  |     Description     |
| ------------ | ------------ | ------ | ---------------- |
| bk_app_code   | string | Yes | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_app_secret | string | Yes | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |


#### Endpoint parameters
| Field  | Type  | Required  | Description  |
| --- | --- | --- | --- |
|  operator   |  string   |  Yes  |  Operator |


Path parameters:

| Field  | Type  | Required  | Description  |
| --- | --- | --- | --- |
|  operation   |  string   |  Yes  |  Operation: start, pause, resume, or revoke |

### Open plugin governance

When `operation=start` and the execution snapshot contains BK-SOPS open plugins (`uniform_api v4.0.0`), BKFlow revalidates before starting:

- The plugin still exists.
- The plugin is still available.
- The plugin is still enabled in the current space.

If validation fails, the task does not start and a `400` error is returned.

When `operation=revoke` succeeds, cancellation requests for associated open plugin instances are dispatched asynchronously. Success means the workflow engine accepted the revocation, not that every remote plugin instance has finished cancelling.

### Request example
```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "operator": "操作人"
}
```


### Response example

```json
{
    "result": true,
    "data": null,
    "message": "success",
    "trace_id": "3f16e62e57c543a9be6cff9556e48d07"
}
```

Open plugin governance failure example:

```json
{
    "result": false,
    "code": 400,
    "data": null,
    "message": "开放插件 [open_plugin_001] 在当前空间未开放"
}
```
### Response parameters

| Field      | Type     | Description                    |
| ------- | ------ | --------------------- |
| result  | bool   | Operation result: true for success, false for failure |
| code    | int / string | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict  | Response data                    |
