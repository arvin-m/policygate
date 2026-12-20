# Customizing

## Sources

A source yields documents. It does not need to remove duplicates; the idempotency key handles them.

```python
from collections.abc import Iterator

from policygate.routing import InboundDocument


class S3Source:
    @property
    def name(self) -> str:
        return "s3"

    def poll(self) -> Iterator[InboundDocument]:
        for key, body in self._list_new_objects():
            yield InboundDocument(
                source_name=self.name,
                origin=f"s3://{self._bucket}/{key}",
                filename=key.rsplit("/", 1)[-1],
                content=body,
                received_at=now_utc(),
            )
```

`DirectorySource` and `ImapSource` are included.

## Destinations

A destination raises to classify a failure. The router handles retries and dead letters.

```python
from policygate.routing import ProcessingResult, TransientDeliveryError


class SlackDestination:
    @property
    def name(self) -> str:
        return "slack"

    def deliver(self, result: ProcessingResult) -> None:
        response = self._client.post(self._url, json=self._format(result))
        if response.status_code >= 500:
            raise TransientDeliveryError(f"slack: HTTP {response.status_code}")
```

Raise `PermanentDeliveryError` for a failure that retrying cannot fix.

## Model providers

```python
from policygate.providers.base import ModelRequest, ModelResponse, TokenUsage


class MyProvider:
    @property
    def name(self) -> str:
        return "mine"

    def complete(self, request: ModelRequest) -> ModelResponse:
        raw = self._call(request.prompt, schema=request.json_schema)
        return ModelResponse(
            content=raw.text,
            model=self._model,
            usage=TokenUsage(input_tokens=raw.in_tokens, output_tokens=raw.out_tokens),
        )
```

The provider must pass `request.json_schema` to the model as a structured output constraint.

## Policies

Add a YAML file to `policies/packs/` and select it with `scripts/ingest.py --pack <id>`.
`conservative.yaml` judges the same contracts more strictly than `standard.yaml`.
[Policy packs](../policies/README.md) lists every field, operator, and option.

## Receiving webhooks

```bash
uv run python scripts/ingest.py --webhook-url https://example.com/hook --webhook-secret "$SECRET"
```

The receiver verifies each request with the same secret:

```python
from policygate.routing import SIGNATURE_HEADER, verify_signature

if not verify_signature(secret, request.body, request.headers[SIGNATURE_HEADER]):
    return 401
```
