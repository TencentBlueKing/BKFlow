### Tenant access constraints

When multi-tenancy is enabled, an all-tenant application must specify the request tenant through `X-Bk-Tenant-Id`. A single-tenant application may omit this header and use the authenticated application tenant in the JWT; any explicit header must match it. The request tenant must match the tenant of the resource's space. An all-tenant application must create separate spaces for each tenant. If the JWT contains an authenticated user, that user's tenant must also match. Missing or mismatched tenant information causes the request to be rejected.

Application-authenticated endpoints do not require an additional user identity. SDK user-authenticated endpoints still require an authenticated user; platform administrators and space administrators cannot cross tenant boundaries. Disabling multi-tenancy preserves single-tenant behavior.

### Resource description

Plugin available versions (SDK endpoint)

Backs the "Plugin Version" dropdown in node configuration. Since builtin/bk_plugin have an always-empty `source_key` that cannot be a path segment, `source_key` is passed as a query parameter; both an empty string and a source key are normalized by the backend.

### Common authentication parameters

| Parameter | Type | Required | Description |
|---------------|--------|----|------------------------------------------------------------|
| bk_app_code | string | Yes | Application ID, available in BlueKing Developer Center > Application settings > Basic information > Authentication information |
| bk_app_secret | string | Yes | Application secret, available in BlueKing Developer Center > Application settings > Basic information > Authentication information |

### HTTP header parameters

| Parameter | Type | Required | Description |
|--------------|--------|----|------------------------------------------------------------|
| X-Bk-Tenant-Id | string | No | Required for all-tenant apps when multi-tenancy is enabled; may be omitted by single-tenant apps; must match the resource space tenant |
| BKFLOW-TOKEN | string | Yes | Access token issued by `/space/{space_id}/apply_token/`; must be valid for the current user and space |

### Endpoint parameters

| Field | Type | Required | Description |
|------------|---------|-----|----------|
| space_id | int | Yes | Space ID |
| plugin_type | string | Yes | Plugin type: builtin/bk_plugin/api |
| plugin_code | string | Yes | Plugin code |
| source_key | string | No | Source id or empty string, normalized by the backend |

### Request example

```
GET /sdk/plugin_catalog/plugins/versions/?space_id=1&plugin_type=api&source_key=api_job&plugin_code=bk_http_request
```

### Response example

```json
{
    "result": true,
    "data": {
        "versions": ["v1.2.0", "v1.3.0"],
        "default_version": "v1.2.0",
        "latest_version": "v1.3.0",
        "status": "enable",
        "disable_reason": ""
    },
    "message": "",
    "code": "0"
}
```

### Response parameters

| Field | Type | Description |
|---------|--------|-----------------------|
| result | bool | Operation result: true for success, false for failure |
| code | string | Response code: 0 for success, any other value for failure |
| message | string | Error message |
| data | dict | Response data |

#### data fields

| Field | Type | Description |
|------------|--------|------|
| versions | array | Available versions; V2/V3 protocol plugins have no version set and only return their single version (one-element array); builtin plugins return all versions of that component; empty array for bk_plugin which has no local version model |
| default_version | string | Default version; for V2/V3 protocol plugins it is their single version |
| latest_version | string | Latest version; for V2/V3 protocol plugins it is their single version |
| status | string | Plugin status in the space plugin catalog: enable / disabled (stopped) / expired (no longer in the source) / pending_review; an empty string means the plugin is not in the catalog (space not migrated yet) and does not mean it is unavailable |
| disable_reason | string | Reason why the plugin is not enabled: a fixed text for expired plugins, the reason filled in by the administrator for stopped plugins; only set when status is disabled or expired |

When the plugin is not enabled (stopped / expired / pending_review), `versions` is an empty array - unavailable plugins provide no version switching.
