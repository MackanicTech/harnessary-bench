"""Harnessary's versioned contribution API client."""
from .client import Client, APIError
__version__="0.1.1"

def submit(result, *, publish=False, url=None, token=None):
    """Validate or stage one normalized run or a list. Explicit publish=True consents to review/publication."""
    client=Client(url=url,token=token)
    rows=result if isinstance(result,list) else [result]
    if not publish:return client.validate(rows)
    return client.submit(rows,publish=True)
