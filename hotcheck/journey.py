"""A loopback-only consumer. Never accepts a deployment URL or a customer token."""
import json
import os
import secrets
import tempfile
from contextlib import contextmanager
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

BASE = Path(__file__).parent
CONFIG = json.loads((BASE / 'scenarios.json').read_text())


@contextmanager
def identity():
    # Fresh Keycloak on the disposable runner. No federation or mail delivery.
    with httpx.Client(base_url="http://127.0.0.1:18981", trust_env=False, timeout=8) as c:
        def login(client, name, password):
            res = c.post('/realms/master/protocol/openid-connect/token', data={
                'grant_type': 'password', 'client_id': client, 'username': name,
                'password': password, 'scope': 'openid'})
            return res.raise_for_status().json()['access_token']

        admin = login('admin-cli', 'hc-admin', os.environ['HC_ADMIN'])
        headers = {'Authorization': 'Bearer ' + admin}
        name = 'hc-' + secrets.token_hex(10)
        password = secrets.token_urlsafe(24)
        path = '/admin/realms/master/users'
        res = c.post(path, headers=headers, json={
            'username': name, 'enabled': True, 'firstName': 'Test', 'lastName': 'Consumer',
            'email': name+'@example.invalid', 'emailVerified': True,
            'credentials': [{'type':'password','value': password,'temporary':False}]})
        res.raise_for_status()
        url = path + '/' + res.headers['Location'].rsplit('/', 1)[1]
        try:
            token = login('admin-cli', name, password)
            info = c.get('/realms/master/protocol/openid-connect/userinfo',
                         headers={'Authorization':'Bearer '+token}).raise_for_status().json()
            assert info['sub'] == url.rsplit('/',1)[1]
            yield info['sub']
        finally:
            c.delete(url, headers=headers).raise_for_status()
            assert c.get(url, headers=headers).status_code == 404
            print('Temporary identity deleted and absence verified')


def exercise(user, classify):
    from app.main import create_app
    with tempfile.TemporaryDirectory(prefix='bif-hotcheck-') as directory:
        state = Path(directory) / 'state.json'
        key = secrets.token_urlsafe(32)
        os.environ.update(BIFURCATE_STATE_PATH=str(state), BIFURCATE_WRITE_TOKEN=key)
        headers = {'Authorization':'Bearer '+key, 'X-RE8CH-Tenant':'test-'+user}
        with TestClient(create_app(), headers=headers) as api:
            def post(path, payload):
                return api.post('/api/v1/'+path, json=payload).raise_for_status().json()
            agent = 'model-'+secrets.token_hex(8)
            post('agents/register', dict(agent_id=agent, version='1', capabilities=['sentiment'], lease_seconds=600))
            for case in CONFIG['cases']:
                task = case['id']+'-'+secrets.token_hex(8)
                message = dict(messageId='msg-'+task, taskId=task, traceId='trace-'+task,
                               sender=user, recipient=agent, parts=[dict(kind='text',content=case['prompt'])])
                assert not post('messages',message)['duplicate']
                assert post('messages',message)['duplicate']
                path = 'tasks/'+task
                post(path+'/claim',dict(agentId=agent))
                def event(status, **extra):
                    post(path+'/events',dict(actorId=agent, targetStatus=status,
                         eventType='task.'+status, summary=status, **extra))
                for stage in ('planning','resource_pending','provisioned','running'):
                    event(stage)
                submitted = api.get('/api/v1/'+path).raise_for_status().json()['message']
                assert submitted['sender']==user
                result = classify(submitted['parts'][0]['content'])
                assert result == case['expected']
                artifact = Path(directory)/task
                artifact.write_text(result)
                event('completed',result=dict(summary=result,artifactUris=[artifact.as_uri()]))
                # Read the persisted result from a second consumer session.
                with TestClient(create_app(), headers={"X-RE8CH-Tenant": headers["X-RE8CH-Tenant"]}) as reader:
                    view = reader.get('/api/v1/'+path).raise_for_status().json()
                    answer = view['task']['result']['summary']
                    assert answer == artifact.read_text() == case['expected']
                    assert view['task']['status']=='completed'
                follow = dict(message, taskId='ack-'+task, messageId='receipt-'+task,
                              parts=[dict(kind='text',content='Reviewed '+answer)])
                post('messages',follow)
                reply = api.get('/api/v1/tasks/ack-'+task).raise_for_status().json()
                assert reply['message']['parts'] == [dict(kind='text', content='Reviewed '+answer, media_type=None)]
                event('releasing')
                event('released')
                assert api.get('/api/v1/'+path).json()['task']['status']=='released'
                print(case['id'], 'completed, acknowledged and released')
    assert not Path(directory).exists()
    print('Run data removed')


if __name__ == '__main__':
    from transformers import pipeline
    classifier = pipeline('text-classification', model=CONFIG['model'], revision=CONFIG['revision'],
                          device=-1, model_kwargs={'use_safetensors': True})
    with identity() as subject:
        exercise(subject, lambda text: classifier(text)[0]['label'])
