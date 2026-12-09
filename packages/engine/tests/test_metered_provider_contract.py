"""Extension contract: bound completions and settle a billable malformed result."""
import json
import pytest
from open_kiln.ai import AI, AIError
from open_kiln.storage import Store


@pytest.mark.parametrize('provider', ['openai', 'anthropic', 'gemini'])
def test_bounded_provider_and_settlement_on_failure(tmp_path, monkeypatch, provider):
    ceiling = 250
    admission, settlements, cancellations = [], [], []
    class Meter:
        def resolve_credentials(self, workspace, selected):
            return {'provider': provider, 'base_url': 'https://example.org', 'model': 'fixture',
                    'max_output_tokens': ceiling, 'api_key': 'test-key'}

        def before_call(self, workspace, selected, model, estimate):
            admission.append(estimate)

        def cancel_call(self, workspace, selected, model):
            cancellations.append(workspace)

        def after_call(self, workspace, trace, usage, cache_hit):
            settlements.append((usage, trace.get('error'), cache_hit))

    usage = {'total_tokens': 77}
    def invalid(url, method, body, headers, **kwargs):
        if provider == 'openai':
            assert body['max_completion_tokens'] == ceiling
            response = {'usage': usage, 'choices': [{'message': {'content': 'incomplete'}}]}
        elif provider == 'anthropic':
            assert body['max_tokens'] == ceiling
            response = {'usage': usage, 'content': [{'type': 'text', 'text': 'No tool output'}]}
        else:
            assert body['generationConfig']['maxOutputTokens'] == ceiling
            response = {'usageMetadata': usage, 'candidates': []}
        assert admission[-1] >= len('雪'.encode()) * 100 + ceiling
        return json.dumps(response).encode(), 'application/json'

    def timeout(*args, **kwargs):
        raise TimeoutError('Provider fixture timed out')

    ai = AI(Store(tmp_path), hook=Meter())
    args = ('w', '雪' * 100, {'type': 'object'})
    monkeypatch.setattr('open_kiln.ai.request_json', invalid)
    with pytest.raises(AIError) as failed:
        ai.generate(*args)
    assert settlements == [(usage, failed.value.trace['error'], False)]
    assert failed.value.trace['usage'] == usage
    assert cancellations == []
    monkeypatch.setattr('open_kiln.ai.request_json', timeout)
    with pytest.raises(AIError):
        ai.generate(*args)
    assert len(admission) == 2 and len(settlements) == 1 and cancellations == ['w']
