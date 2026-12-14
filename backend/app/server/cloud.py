"""Browser keys are scoped to the installing Chrome extension and provider."""
import re

from fastapi import APIRouter, HTTPException, Request

from ..core.errors import EngineNotAvailableError
from ..engines.api_engine import ApiEngine, ENDPOINTS

router = APIRouter()


def account(connection, provider):
    origin = connection.headers.get('origin', '')
    if not re.fullmatch(r'chrome-extension://[a-p]{32}', origin):
        raise ValueError('Use the PersianFlow extension to access cloud translation.')
    if provider not in ENDPOINTS:
        raise ValueError('Unsupported provider.')
    return origin.split('//')[1] + ':' + provider


def credential(user, action='read', key=None):
    try:
        import keyring
        if action == 'save':
            keyring.set_password('PersianFlow', user, key)
        elif action == 'delete':
            if keyring.get_password('PersianFlow', user):
                keyring.delete_password('PersianFlow', user)
        else:
            return keyring.get_password('PersianFlow', user)
    except Exception:
        raise EngineNotAvailableError('Secure storage unavailable. Install requirements-lite.txt and unlock your OS keyring.') from None


def resolve_engine(connection, name):
    registry = connection.app.state.registry
    if not isinstance(name, (str, type(None))):
        raise ValueError('Invalid engine.')
    selected = (name or registry.config.default_engine).strip()
    if selected.startswith('api:v1:'):
        provider, _, model = selected[7:].partition(':')
        user = account(connection, provider)
        return ApiEngine(provider, model, lambda: credential(user),
                         registry.config.limits.max_input_chars)
    if selected.lower() == 'api':
        raise ValueError('Select a provider and model in Cloud API settings.')
    return registry.get(name)


@router.post('/api/cloud/{action}')
def manage_key(action: str, request: Request, body: dict):
    provider = body.get('provider')
    try:
        user = account(request, str(provider))
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from exc
    if action == 'delete':
        credential(user, 'delete')
    elif action in ('test', 'save'):
        key = body.get('key', '')
        if not isinstance(key, str) or not re.fullmatch(r'[!-~]{0,1200}', key):
            raise HTTPException(400, 'Invalid key format.')
        try:
            engine = ApiEngine(provider, str(body.get('model', '')),
                               lambda: key or credential(user))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        engine.load()
        if action == 'test':
            engine.translate('Hello!')
        elif key:
            credential(user, 'save', key)
    elif action != 'status':
        raise HTTPException(404, 'Unknown action.')
    return {'configured': bool(credential(user))}
