### Resource description

Apply for a BKFlow resource access token on behalf of a specified user.

Regular users must continue to use `/space/{space_id}/apply_token/`. This endpoint
is for callers that need to explicitly select the token subject.

### Security constraints

- The caller must pass API Gateway app authentication, user authentication, and resource permission checks.
- The caller app must be bound to the target space and have permission for this API resource.
- `username` is the token subject, not the operator. The operator comes from the gateway JWT and is written to the call log.
- The caller backend must validate its own business permissions before forwarding any `username` or `grants`.
- The target user must still log in to BKFlow with the same username; the page validates `BKFLOW-TOKEN` against the authenticated user.

### Request

Path parameter:

| Name | Type | Required | Description |
| --- | --- | --- | --- |
| space_id | integer | Yes | BKFlow space ID |

Legacy single-grant request:

```json
{
  "username": "product",
  "resource_type": "TASK",
  "resource_id": "142",
  "permission_type": "VIEW"
}
```

Composite request:

```json
{
  "username": "product",
  "grants": [
    {"resource_type": "TASK", "resource_id": "142", "permission_type": "VIEW"},
    {"resource_type": "TEMPLATE", "resource_id": "88", "permission_type": "VIEW"}
  ]
}
```

`username` must be 1-32 characters and may contain letters, digits, underscore, dot, `@`, `+`, and `-`.

### Response

```json
{
  "result": true,
  "data": {
    "space_id": 1,
    "user": "product",
    "token": "<BKFLOW_TOKEN>",
    "resource_type": "TASK",
    "resource_id": "142",
    "expired_time": "2026-11-26T12:00:00Z"
  },
  "code": 0
}
```

Composite requests return `grants` instead of top-level `resource_type` and `resource_id`.

The endpoint returns HTTP 403 when app authentication, user authentication, resource
permission, or space binding fails. Parameter and resource validation errors use the
same envelope as `apply_token`.

### Gateway configuration

Resource path: `POST /space/{space_id}/apply_token_by_username/`

Grant this resource permission to the caller app. The caller app must also be bound
to the target space.
