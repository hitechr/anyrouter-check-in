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


def test_load_accounts_config_accepts_pat_without_api_user_or_cookies(monkeypatch):
	import json

	from utils.config import load_accounts_config

	monkeypatch.delenv('STATS_OUTPUT_PATH', raising=False)
	monkeypatch.setenv('ANYROUTER_ACCOUNTS', json.dumps([{'name': 'PAT', 'access_token': '  nap_test_token_123  '}]))

	accounts = load_accounts_config()
	assert accounts is not None
	assert len(accounts) == 1
	assert accounts[0].has_access_token() is True
	assert accounts[0].access_token == 'nap_test_token_123'
	assert 'nap_test_token_123' not in repr(accounts[0])


def test_run_check_in_requests_uses_pat_directly_without_refresh(monkeypatch):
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
			assert not url.endswith('/api/user/auth/refresh'), 'PAT mode must not call auth/refresh'
			recorded.setdefault('posts', []).append((url, dict(headers or {})))
			return FakeResponse(200, {'success': True, 'message': 'Check-in successful'})

		def get(self, url, headers=None, timeout=None):
			recorded.setdefault('gets', []).append((url, dict(headers or {})))
			return FakeResponse(200, {'success': True, 'data': {'quota': 5000000, 'used_quota': 0}})

	monkeypatch.setattr(checkin.httpx, 'Client', FakeClient)
	provider = SimpleNamespace(
		domain='https://anyrouter.top',
		sign_in_path='/api/user/checkin',
		user_info_path='/api/user/self',
		auth_refresh_path='/api/user/auth/refresh',
		api_user_key='new-api-user',
		needs_manual_check_in=lambda: True,
	)
	account = SimpleNamespace(api_user=None, access_token='nap_secret_pat')

	success, before, after = checkin.run_check_in_requests({'acw_tc': '1'}, account, 'PAT', provider)

	assert success is True
	assert before is not None and before['quota'] == 10.0
	assert after is not None and after['quota'] == 10.0
	assert recorded['gets'][0][1]['Authorization'] == 'Bearer nap_secret_pat'
	assert 'new-api-user' not in recorded['gets'][0][1]
	assert recorded['posts'][0][0] == 'https://anyrouter.top/api/user/checkin'
	assert recorded['posts'][0][1]['Authorization'] == 'Bearer nap_secret_pat'


async def test_check_in_account_prefers_pat_over_password_and_allows_empty_cookies(monkeypatch):
	from utils.config import AccountConfig, AppConfig, ProviderConfig

	called: dict = {}

	async def must_not_login(*_args, **_kwargs):
		raise AssertionError('PAT account should not trigger email/password login')

	async def fake_prepare_cookies(_name, _provider, user_cookies):
		called['user_cookies'] = user_cookies
		return {}

	def fake_run(all_cookies, account, account_name, provider_config, **_kwargs):
		called['all_cookies'] = all_cookies
		called['token'] = account.access_token
		return True, None, None

	monkeypatch.setattr(checkin, 'login_with_credentials', must_not_login)
	monkeypatch.setattr(checkin, 'prepare_cookies', fake_prepare_cookies)
	monkeypatch.setattr(checkin, 'run_check_in_requests', fake_run)

	app_config = AppConfig(
		providers={'custom': ProviderConfig(name='custom', domain='https://example.com', sign_in_path='/api/user/checkin')}
	)
	account = AccountConfig(
		cookies=None,
		provider='custom',
		name='PAT',
		email='user@example.com',
		password='pw',
		access_token='nap_priority_token',
	)

	success, _, _ = await checkin.check_in_account(account, 0, app_config)
	assert success is True
	assert called == {'user_cookies': {}, 'all_cookies': {}, 'token': 'nap_priority_token'}
