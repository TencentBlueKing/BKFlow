### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

Global spaces require a verified user. The creator or operator must match that user. Open plugin callbacks retain their callback authentication.

For global spaces, non-callback node operations accept retry, skip, callback, forced_fail, skip_exg and skip_cpg. Invalid actions return business code 400 before dispatching an execution command. `skip_exg` requires `flow_id`; `skip_cpg` requires `flow_ids` and `converge_gateway_id`. Missing required parameters return business code 400 without dispatching. Flow IDs must be strings belonging to the current node, and `skip_cpg`'s `converge_gateway_id` must match the gateway configured on the current node; otherwise business code 400 is returned. Operations disallowed by the current task or node state or type return a sanitized business error (business code 400, `data=null`) without internal engine details.

Failed application, tenant or required user identity checks return HTTP 403.

### Resource description

Operate on a task node

### Common authentication parameters
| Parameter          | Type   | Required | Description                                                       |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code   | string | Yes  | Application ID (app ID), available in BlueKing Developer Center > Application settings > Basic information > Authentication information     |
| bk_app_secret | string | Yes  | Application secret (app secret), available in BlueKing Developer Center > Application settings > Basic information > Authentication information |


#### Endpoint parameters
| Field       | Type     | Required | Description  |
|----------|--------|----|-----|
| operator | string | Yes  | Operator |

Additional parameters for the operation

| Operation type        | Required parameters    | Type          | Meaning       | Example                      |
|-------------|---------|-------------|----------|-------------------------|
| retry       | inputs  | json        | Node retry inputs   | {"param1": "value1"}    |
| callback    | data    | json/string | Callback data     | "this is callback data" |
| forced_fail | ex_data | str         | Forced failure error message | "forced fail by xxx"    |
| skip_exg    | flow_id | string      | ID of the exclusive gateway outgoing flow to skip | {"flow_id": "flow_123"} |
| skip_cpg    | flow_ids, converge_gateway_id | list[string], string | IDs of the parallel gateway outgoing flows to skip and the converge gateway node ID | {"flow_ids": ["flow_1", "flow_2"], "converge_gateway_id": "gw_123"} |

### Special parameters

#### Open plugin callbacks

When `operation=callback` and the current node receives a callback through the BK-SOPS open plugin gateway, an explicit `operator` is no longer required in the request body. Instead:

1. Supply `X-Callback-Token` in the request headers.
2. Supply the open plugin callback data in the request body.

Header example:

| Header name        | Type     | Required | Description                       |
|-------------------|----------|------|----------------------------|
| X-Callback-Token  | string   | Yes   | Callback token dynamically issued by BKFlow during execute |

Open plugin callback body fields:

| Field                | Type     | Required | Description |
|---------------------|----------|------|------|
| open_plugin_run_id  | string   | Yes   | BK-SOPS open plugin execution instance ID |
| status              | string   | Yes   | Callback status, such as `SUCCEEDED` / `FAILED` |
| outputs             | dict     | No   | Plugin outputs |
| error_message       | string   | No   | Failure reason |
| truncated           | bool     | No   | Whether outputs were truncated |
| truncated_fields    | list     | No   | List of truncated fields |

Open plugin callback fields are checked for types and required values before forwarding to the engine. For example, a missing `status` returns `code=400` without triggering a node callback.

When `operation=forced_fail` succeeds, cancellation of the associated open plugin execution instance is dispatched asynchronously. Endpoint success means the node has entered the forced-failure state; it does not mean the remote plugin instance has finished cancelling.


Path parameters:

| Field        | Type     | Required | Description                                       |
|-----------|--------|----|------------------------------------------|
| operation | string | Yes  | Operation: retry, skip, callback, forced_fail, skip_exg, or skip_cpg |

### Request example
```json
{
    "bk_app_code": "xxxx",
    "bk_app_secret": "xxxx",
    "bk_username or bk_token": "xxxx",
    "operator": "操作人"
}
```

Open plugin callback example:

```json
{
    "open_plugin_run_id": "8d3d6dc2f7cf4c5395b3a3c0ec5a37f1",
    "status": "SUCCEEDED",
    "outputs": {
        "job_instance_id": 1001
    }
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
### Response parameters

| Field      | Type     | Description                    |
|---------|--------|-----------------------|
| result  | bool   | Operation result: true for success, false for failure |
| code    | int    | Response code: 0 for success, any other value for failure     |
| message | string | Error message                  |
| data    | dict   | Response data                  |
