# tenantcloud

Async Python port of the unofficial TenantCloud client library.

TenantCloud does not provide a public API. This package targets TenantCloud's internal endpoints and may need updates if those endpoints change.

```python
from tenantcloud import CdpTokenProvider, FileTokenStore, TenantCloudClient

token_store = FileTokenStore("tokens.json")
token_provider = CdpTokenProvider(token_store=token_store, allow_interactive_login=True)

async with TenantCloudClient(token_provider) as tc:
    user = await tc.get_user_info()
    contacts = await tc.contacts.only_tenants().get_all()
```
