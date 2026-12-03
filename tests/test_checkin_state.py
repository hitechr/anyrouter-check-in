import sys
from pathlib import Path
from types import SimpleNamespace

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import checkin
from checkin import generate_balance_hash


def test_balance_hash_changes_when_quota_changes():
	before = {'account_1': {'quota': 100.0, 'used': 20.0}}
	after = {'account_1': {'quota': 125.0, 'used': 20.0}}

	assert generate_balance_hash(before) != generate_balance_hash(after)


def test_balance_hash_changes_when_used_quota_changes():
	before = {'account_1': {'quota': 100.0, 'used': 20.0}}
	after = {'account_1': {'quota': 100.0, 'used': 21.0}}

	assert generate_balance_hash(before) != generate_balance_hash(after)


def test_balance_hash_is_stable_for_equivalent_balances():
	left = {
		'account_2': {'quota': 50.0, 'used': 1.0},
		'account_1': {'quota': 100.0, 'used': 20.0},
	}
	right = {
		'account_1': {'used': 20.0, 'quota': 100.0},
		'account_2': {'used': 1.0, 'quota': 50.0},
	}

	assert generate_balance_hash(left) == generate_balance_hash(right)


def test_run_check_in_requests_refreshes_jwt_and_passes_authorization(monkeypatch):
	monkeypatch.delenv('STATS_ONLY', raising=False)
	recorded: dict = {}

	class FakeResponse:
		def __init__(self, status_code: int, payload: dict):
			self.status_code = status_code
			self._payload = payload

		def json(self):
			return self._payload

	class FakeClient:
		def __init__(self, **_kwargs):
			self.cookies = SimpleNamespace(update=lambda cookies: recorded.setdefault('cookies', dict(cookies)))

		def __enter__(self):
			return self

		def __exit__(self, *_args):
			return False

		def post(self, url, headers=None, timeout=None):
			recorded.setdefault('posts', []).append((url, dict(headers or {}), timeout))
			if url.endswith('/api/user/auth/refresh'):
				return FakeResponse(
					200,
					{
						'success': True,
						'data': {'access_token': 'jwt-token-123', 'token_type': 'Bearer'},
					},
				)
			if url.endswith('/api/user/checkin'):
				return FakeResponse(
					200,
					{
						'success': True,
						'message': 'Check-in successful',
						'data': {'checkin_date': '2026-12-01', 'quota_awarded': 12500000},
					},
				)
			raise AssertionError(f'Unexpected POST {url}')

		def get(self, url, headers=None, timeout=None):
			recorded.setdefault('gets', []).append((url, dict(headers or {}), timeout))
			return FakeResponse(200, {'success': True, 'data': {'quota': 12500000, 'used_quota': 0}})

	monkeypatch.setattr(checkin.httpx, 'Client', FakeClient)
	provider = SimpleNamespace(
		domain='https://anyrouter.top',
		sign_in_path='/api/user/checkin',
		user_info_path='/api/user/self',
		auth_refresh_path='/api/user/auth/refresh',
		api_user_key='new-api-user',
		needs_manual_check_in=lambda: True,
	)
	account = SimpleNamespace(api_user='81028')

	success, before, after = checkin.run_check_in_requests(
		{'new_api_refresh': 'refresh-cookie'}, account, 'Primary', provider
	)

	assert success is True
	assert before is not None and before['quota'] == 25.0
	assert after is not None and after['quota'] == 25.0
	assert recorded['posts'][0][0] == 'https://anyrouter.top/api/user/auth/refresh'
	assert recorded['posts'][0][1]['Cache-Control'] == 'no-cache, no-store'
	assert recorded['posts'][0][1]['Origin'] == 'https://anyrouter.top'
	assert recorded['gets'][0][1]['Authorization'] == 'Bearer jwt-token-123'
	assert recorded['posts'][1][0] == 'https://anyrouter.top/api/user/checkin'
	assert recorded['posts'][1][1]['Authorization'] == 'Bearer jwt-token-123'


def test_run_check_in_requests_aborts_when_jwt_refresh_fails(monkeypatch):
	monkeypatch.delenv('STATS_ONLY', raising=False)

	class FakeResponse:
		status_code = 401

		def json(self):
			return {'success': False, 'code': 'AUTH_REFRESH_TOKEN_INVALID', 'message': 'invalid'}

	class FakeClient:
		def __init__(self, **_kwargs):
			self.cookies = SimpleNamespace(update=lambda _cookies: None)

		def __enter__(self):
			return self

		def __exit__(self, *_args):
			return False

		def post(self, url, headers=None, timeout=None):
			assert url == 'https://anyrouter.top/api/user/auth/refresh'
			return FakeResponse()

		def get(self, *_args, **_kwargs):
			raise AssertionError('get_user_info must not run when JWT refresh fails')

	monkeypatch.setattr(checkin.httpx, 'Client', FakeClient)
	provider = SimpleNamespace(
		domain='https://anyrouter.top',
		sign_in_path='/api/user/checkin',
		user_info_path='/api/user/self',
		auth_refresh_path='/api/user/auth/refresh',
		api_user_key='new-api-user',
		needs_manual_check_in=lambda: True,
	)
	account = SimpleNamespace(api_user='81028')

	success, before, after = checkin.run_check_in_requests(
		{'new_api_refresh': 'expired'}, account, 'Primary', provider
	)

	assert success is False
	assert before is None
	assert after is None
