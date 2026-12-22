### Tenant access constraints

With multi-tenancy enabled, a global application selects the request tenant with `X-Bk-Tenant-Id`. A single-tenant application defaults to its verified tenant. An explicit header and any authenticated user must match the request tenant.

For a `single` space, the request tenant must own the space. For a `global` space owned by `system`, use its bound global application. Resource access is scoped to the request tenant and existing grants. Space and template bindings still apply.

This endpoint requires an authenticated user.

### Resource description

Terminate a workflow debug run (SDK endpoint)

### HTTP header parameters

| Parameter         | Type | Required | Description |
|--------------| --- | --- | --- |
| BKFLOW-TOKEN | string | Yes | Access token obtained from `/space/{space_id}/apply_token/`, with permission type `MOCK` |

### Endpoint parameters

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| space_id | int | Yes | Space ID |
| template_id | int | Yes | Workflow template ID |
| node_id | string | No | Node ID. When supplied, terminate that node and reset it to not_run; otherwise terminate the current global debug task. |

### Terminate a single node

Request example:

```json
{
  "space_id": 1,
  "template_id": 100,
  "node_id": "node1"
}
```

Example `data` response:

```json
{
  "status": "idle",
  "reset_node_ids": ["node1"]
}
```

Successful single-node termination means state reconciliation is complete; there is no need to wait for `terminating`. On the next debug-context query, the target node's
`nodes[].status` is `not_run`; its inputs, outputs, duration, error, and log references are cleared. The context `status` is `idle`, and
`last_run_status` is `not_run`.

### Terminate global debugging

Request example:

```json
{
  "space_id": 1,
  "template_id": 100
}
```

Example `data` response:

```json
{
  "status": "terminating"
}
```

After receiving `terminating`, keep polling the debug context. A context `status` of `idle` means termination is complete; at that point,
`last_run_status` is `revoked`, displayed as "Debugging terminated". Nodes still in `running | waiting | paused` states
revert to `not_run`; completed or naturally failed nodes retain their states.
