import json
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.core.config import AppConfig
from app.core.errors import TranslationFailedError
from app.core.factory import create_engine
from app.engines.api_engine import ApiEngine
from app.server.main import create_app


@pytest.fixture
def client(monkeypatch):
    keys = {}

    def credential(user, action='read', key=None):
        if action == 'save':
            keys[user] = key
        if action == 'delete':
            keys.pop(user, None)
        return keys.get(user)

    monkeypatch.setattr('app.server.cloud.credential', credential)
    with TestClient(create_app(AppConfig()), headers={
            'origin': 'chrome-extension://' + 'a' * 32}) as c:
        yield c


def reply(data):
    response = Mock(status_code=200)
    response.json.return_value = {'choices': [{'message': {'content': json.dumps(data)}}]}
    return response


def test_batch_order_and_partial_retry(monkeypatch):
    post = Mock(side_effect=[reply({'2': 'سه', '0': 'یک'}), reply({'1': 'دو'})])
    monkeypatch.setattr('requests.post', post)
    monkeypatch.setenv('PERSIANFLOW_PROVIDER', 'openrouter')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'dummy')
    engine = create_engine('api', AppConfig())
    assert engine.translate_batch(['One', 'Two', 'Three']) == ['یک', 'دو', 'سه']
    assert post.call_args.args[0].startswith('https://openrouter.ai/')
    assert json.loads(post.call_args.kwargs['json']['messages'][1]['content']) == {'1': 'Two'}


def test_key_lifecycle_and_session(client, monkeypatch):
    post = Mock(return_value=reply({'0': 'سلام'}))
    monkeypatch.setattr('requests.post', post)
    settings = {'provider': 'openai', 'model': 'mini', 'key': 'dummy'}
    assert client.post('/api/cloud/save', json=settings).json() == {'configured': True}
    engine = 'api:v1:openai:mini'
    with client.websocket_connect('/ws/subtitles') as ws:
        ws.send_json({'content': 'WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nHello\n',
                      'engine': engine})
        assert ws.receive_json()['done'] == 0
        assert ws.receive_json()['done'] == 1
        cue = ws.receive_json()['cues'][0]
        assert (cue['text'], cue['start_ms'], cue['end_ms']) == ('سلام', 1000, 3000)
        assert ws.receive_json()['session_id']
    body = {'engine': engine, 'text': 'Hello'}
    assert client.post('/api/translate', json=body).json()['cached']
    body['engine'] += '-other'
    assert not client.post('/api/translate', json=body).json()['cached']
    assert post.call_count == 2
    assert client.post('/api/cloud/delete', json={'provider': 'openai'}).json() == {'configured': False}
    assert client.post('/api/translate', json=body).status_code == 503


def test_browser_origin_required(client):
    headers = {'origin': 'https://www.youtube.com'}
    assert client.post('/api/cloud/status', headers=headers, json={'provider': 'openai'}).status_code == 403
    assert client.post('/api/translate', headers=headers,
                       json={'text': 'Hello', 'engine': 'api:v1:openai:mini'}).status_code == 400


def test_invalid_key_is_redacted(monkeypatch):
    post = Mock(return_value=Mock(status_code=401, text='dummy'))
    monkeypatch.setattr('requests.post', post)
    with pytest.raises(TranslationFailedError, match='^Invalid API key.$'):
        ApiEngine('openai', 'mini', lambda: 'dummy').translate('Hello')
    assert post.call_count == 1
