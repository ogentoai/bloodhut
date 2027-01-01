"""Uses boat's own library for Python with our server. It only gets another address.
    KEY=boat_… BASE=https://api.hut.test/api/v1 CA=root.crt PYTHONPATH=/path/to/boat_sdk/.. python3 boat-sdk.py"""
import os, tempfile, time
from boat_sdk import ApiClient, BoatApi, Configuration
from boat_sdk import boat_helpers as H
from boat_sdk.models.create_sandbox_request import CreateSandboxRequest
from boat_sdk.models.network_policy_request import NetworkPolicyRequest
c = Configuration(host=os.environ['BASE'], access_token=os.environ['KEY'])
if os.environ.get('CA'): c.ssl_ca_cert = os.environ['CA']
api = BoatApi(ApiClient(c)); t = time.time()


def say(what):
    global t
    print(f'{what:34} ok, {(time.time() - t) * 1000:.0f} ms'); t = time.time()


def is_(a, b):
    if a != b: raise SystemExit(f'FAILED: {a!r} and not {b!r}')


i = api.create(create_sandbox_request=CreateSandboxRequest(type='small', ttl_seconds=600, network=NetworkPolicyRequest(mode='allow', allow=['example.com']))).sandbox.id
try:
    s = H.wait_until_ready(api, i, poll_interval_seconds=0.05); is_((s.type, s.network.mode), ('small', 'allow')); say('create, wait_until_ready')
    r = H.exec_command(api, i, 'echo hello; exit 2'); r = getattr(r, 'actual_instance', r); is_((r.stdout, r.exit_code), ('hello\n', 2)); say('exec_command')
    H.write_text(api, i, 'x/y.txt', 'text é'); is_(H.read_text(api, i, 'x/y.txt'), 'text é'); say('write_text, read_text')
    f = list(H.stream_command(api, i, 'for i in 1 2 3; do echo $i; sleep 0.05; done')); is_((''.join(x['data'] for x in f if x['type'] == 'stdout'), f[-1]['exitCode']), ('1\n2\n3\n', 0)); say('stream_command')
    f = list(H.run_command(api, i, 'for i in 1 2 3; do echo $i; sleep 0.3; done; exit 7')); is_((''.join(x['data'] for x in f if x['type'] == 'stdout'), f[-1]['type'], f[-1]['exitCode']), ('1\n2\n3\n', 'exit', 7)); say('run_command')
    d = tempfile.mkdtemp(); open(d + '/a', 'w').write('A'); H.push_dir(api, i, d, 'repo'); H.pull_dir(api, i, 'repo', d + '/back'); is_(open(d + '/back/a').read(), 'A'); say('push_dir, pull_dir')
    is_(api.list_files(i, path='repo').files[0].name, 'a'); is_(len(api.sandboxes(limit=5).sandboxes) > 0, True); api.limits(); api.get_network_policy(i, include=['inboundAllow']); api.usage(i); api.metrics(i); api.environments(); say('lists, limits, usage and more')
finally: H.stop_and_remove(api, i, delete=True)
say('stop_and_remove'); print('all ok')
