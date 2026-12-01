import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync, mkdirSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import http from 'node:http';
import { createGateway } from '../src/server.mjs';
import { createBroker, decodeLogs } from '../src/broker.mjs';
import { operation, executor } from '../src/operations.mjs';
import { redact, Failure } from '../src/common.mjs';

const env = {
  GATEWAY_TOKEN: 'a'.repeat(32),
  APPROVER_TOKEN: 'b'.repeat(32),
  BROKER_TOKEN: 'c'.repeat(32),
};
const policy = {
  services: {
    vaultwarden: { container: 'vaultwarden', restart: 'CONFIRM' },
    homepage: { container: 'homepage', restart: 'AUTO_SAFE' },
    caddy: { container: 'caddy', restart: 'DENY' },
  },
  workflows: { 'fixture-workflow': { permission: 'CONFIRM' } },
  projects: { mentory: '/vaults/coding' },
};
async function fixture(t, execute, configuredPolicy = policy) {
  const state = mkdtempSync(`${tmpdir()}/gateway-test-`);
  const { server } = createGateway({ env, policy: configuredPolicy, state, execute });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(async () => {
    await new Promise((resolve) => server.close(resolve));
    rmSync(state, { recursive: true });
  });
  const request = async (
    path,
    { admin = false, method = 'GET', data, approval, token, headers = {} } = {},
  ) => {
    const response = await fetch(`http://127.0.0.1:${server.address().port}${path}`, {
      method,
      headers: {
        authorization: `Bearer ${token ?? (admin ? env.APPROVER_TOKEN : env.GATEWAY_TOKEN)}`,
        'content-type': 'application/json',
        'x-session-id': 'session-1',
        'x-user-request': encodeURIComponent('Sprawdź usługę'),
        ...(approval ? { 'x-approval-id': approval } : {}),
        ...headers,
      },
      body: data === undefined ? undefined : JSON.stringify(data),
    });
    return { status: response.status, data: await response.json() };
  };
  return { request, state };
}

test('unauthorized access and agent self-approval cannot call a tool', async (t) => {
  let calls = 0;
  const { request } = await fixture(t, async () => {
    calls++;
  });
  assert.equal((await request('/flowforge/workflows', { token: 'invalid' })).status, 401);
  assert.equal((await request('/approvals')).status, 401);
  assert.equal((await request('/homelab/services/missing')).status, 403);
  assert.equal(
    (await request('/homelab/services/caddy/restart', { method: 'POST', data: {} })).status,
    403,
  );
  assert.equal(calls, 0);
});

test('inspection authentication must be independent of planning, gateway, approver and broker credentials', (t) => {
  const state = mkdtempSync(`${tmpdir()}/inspection-auth-test-`);
  t.after(() => rmSync(state, { recursive: true }));
  const configured = {
    ...env,
    FLOWFORGE_TOKEN: 'd'.repeat(32),
    FLOWFORGE_INSPECT_URL: 'http://inspection.fixture',
  };
  for (const token of [
    undefined,
    'short',
    configured.FLOWFORGE_TOKEN,
    env.GATEWAY_TOKEN,
    env.APPROVER_TOKEN,
    env.BROKER_TOKEN,
  ]) {
    assert.throws(
      () =>
        createGateway({ env: { ...configured, FLOWFORGE_INSPECT_TOKEN: token }, policy, state }),
      /INVALID_INSPECTION_AUTH_CONFIG/,
    );
  }
  assert.doesNotThrow(() =>
    createGateway({
      env: { ...configured, FLOWFORGE_INSPECT_TOKEN: 'e'.repeat(32) },
      policy,
      state,
    }),
  );
  for (const flowforgeReadProjects of ['mentory', ['../mentory'], [false]]) {
    assert.throws(
      () => createGateway({ env, policy: { ...policy, flowforgeReadProjects }, state }),
      /INVALID_INPUT/,
    );
  }
});

test('FlowForge read tools require exact allowed projects and never create approvals', async (t) => {
  const configured = { ...policy, flowforgeReadProjects: ['mentory'] };
  const calls = [];
  const { request, state } = await fixture(
    t,
    async (tool, args) => {
      calls.push({ tool, args });
      return { project: args.project, execution_allowed: false };
    },
    configured,
  );
  const actions = {
    '': 'getProject',
    '/catalog': 'getCatalog',
    '/status': 'getProjectStatus',
    '/doctor': 'doctor',
    '/sync-preview': 'previewSync',
  };
  for (const [suffix, action] of Object.entries(actions)) {
    const result = await request('/flowforge/projects/mentory' + suffix);
    assert.equal(result.status, 200);
    assert.equal(calls.at(-1).tool, 'flowforge.' + action);
    assert.deepEqual(calls.at(-1).args, { project: 'mentory' });
    assert.equal(operation('flowforge.' + action, { project: 'mentory' }, configured), 'READ');
    assert.throws(
      () => operation('flowforge.' + action, { project: 'mentory', apply: true }, configured),
      /INVALID_INPUT/,
    );
    assert.throws(() => operation('flowforge.' + action, {}, configured), /INVALID_INPUT/);
    assert.throws(
      () => operation('flowforge.' + action, { project: '../mentory' }, configured),
      /INVALID_INPUT/,
    );
    assert.throws(
      () => operation('flowforge.' + action, { project: 'mentory' }, policy),
      /PROJECT_NOT_ALLOWED/,
    );
  }
  const before = calls.length;
  assert.equal((await request('/flowforge/projects/other')).status, 403);
  assert.equal((await request('/flowforge/projects/mentory?workflow=execution')).status, 400);
  assert.equal((await request('/flowforge/projects?project=other')).status, 400);
  assert.equal(
    (await request('/flowforge/projects/mentory', { method: 'POST', data: {} })).status,
    405,
  );
  assert.equal((await request('/flowforge/projects/mentory/reset')).status, 404);
  assert.equal((await request('/flowforge/projects/mentory/sync')).status, 404);
  assert.equal((await request('/flowforge/projects', { token: env.APPROVER_TOKEN })).status, 401);
  assert.equal(
    (await request('/flowforge/projects', { headers: { 'x-session-id': '' } })).status,
    400,
  );
  assert.equal(calls.length, before);
  assert.deepEqual(readdirSync(`${state}/approvals`), []);
  assert.ok(readFileSync(`${state}/audit.jsonl`, 'utf8').includes('flowforge.getCatalog'));
  // Discovery adds no host execution workflow, and old planning approval is preserved.
  assert.equal(
    (await request('/flowforge/run', { method: 'POST', data: { workflow: 'default' } })).status,
    403,
  );
});

test('FlowForge inspection executor forwards GET only, filters discovery and rejects mismatched upstream identity', async (t) => {
  const requests = [];
  let wrongIdentity = false;
  const upstream = http.createServer((req, res) => {
    requests.push({ method: req.method, path: req.url, authorization: req.headers.authorization });
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(
      JSON.stringify(
        req.url === '/projects'
          ? { projects: [{ project: 'mentory', private: 'omit' }, { project: 'hidden' }] }
          : {
              project: wrongIdentity ? 'hidden' : 'mentory',
              execution_allowed: false,
              scope: 'host_configuration',
            },
      ),
    );
  });
  await new Promise((resolve) => upstream.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => upstream.close(resolve)));
  const configured = { ...policy, flowforgeReadProjects: ['mentory'] };
  const execute = executor(
    {
      FLOWFORGE_INSPECT_URL: `http://127.0.0.1:${upstream.address().port}`,
      FLOWFORGE_INSPECT_TOKEN: 'inspection-token',
    },
    configured,
  );
  assert.deepEqual(await execute('flowforge.listProjects', {}), {
    scope: 'configured_read_access',
    projects: [{ project: 'mentory', access: 'READ' }],
  });
  for (const [tool, suffix] of Object.entries({
    getProject: '',
    getCatalog: '/catalog',
    getProjectStatus: '/status',
    doctor: '/doctor',
    previewSync: '/sync-preview',
  })) {
    await execute('flowforge.' + tool, { project: 'mentory' });
    assert.deepEqual(requests.at(-1), {
      method: 'GET',
      path: '/projects/mentory' + suffix,
      authorization: 'Bearer inspection-token',
    });
  }
  wrongIdentity = true;
  await assert.rejects(
    execute('flowforge.getCatalog', { project: 'mentory' }),
    /INVALID_INSPECTION_RESPONSE/,
  );
  await assert.rejects(
    executor({}, configured)('flowforge.listProjects', {}),
    /FLOWFORGE_INSPECTION_NOT_CONFIGURED/,
  );
});

test('service discovery returns only configured policy coverage without a broker or Docker backend', async (t) => {
  const configuredPolicy = {
    services: {
      custom_app: { container: 'private-container-name', restart: 'CONFIRM' },
      blocked_app: { container: 'another-private-container', restart: 'DENY' },
      safe_app: { container: 'private-safe-container', restart: 'AUTO_SAFE' },
    },
    workflows: { 'private-workflow': { permission: 'CONFIRM' } },
    projects: { default: '/vaults/private-host-path' },
  };
  // The real executor has no broker URL or token. Any upstream call would fail.
  const { request, state } = await fixture(t, undefined, configuredPolicy);
  const expected = {
    coverage: 'configured_tool_coverage',
    services: [
      { service: 'custom_app', restart: 'CONFIRM' },
      { service: 'blocked_app', restart: 'DENY' },
      { service: 'safe_app', restart: 'AUTO_SAFE' },
    ],
  };
  const result = await request('/homelab/services');
  assert.equal(result.status, 200);
  // Exact allowlist excludes containers, paths, credentials, environment and live state.
  assert.deepEqual(result.data, { success: true, data: expected });
  assert.deepEqual(readdirSync(`${state}/approvals`), []);
  assert.ok(readFileSync(`${state}/audit.jsonl`, 'utf8').includes('"tool":"homelab.listServices"'));
  assert.equal(operation('homelab.listServices', {}, configuredPolicy), 'READ');
  assert.throws(
    () => operation('homelab.listServices', { service: 'custom_app' }, configuredPolicy),
    /INVALID_INPUT/,
  );
  assert.deepEqual(
    await executor({}, { ...configuredPolicy, services: {} })('homelab.listServices', {}),
    { coverage: 'configured_tool_coverage', services: [] },
  );
  // Returned restart levels neither grant authorization nor bypass confirmation.
  assert.equal(
    (await request('/homelab/services/blocked_app/restart', { method: 'POST', data: {} })).status,
    403,
  );
  assert.equal(
    (await request('/homelab/services/custom_app/restart', { method: 'POST', data: {} })).data
      .error,
    'APPROVAL_REQUIRED',
  );
});

test('service discovery requires gateway authentication and audit context and rejects inputs', async (t) => {
  let calls = 0;
  const { request } = await fixture(t, async () => {
    calls++;
    return {};
  });
  for (const token of ['', 'invalid', env.APPROVER_TOKEN, env.BROKER_TOKEN]) {
    assert.equal((await request('/homelab/services', { token })).status, 401);
  }
  assert.equal(
    (await request('/homelab/services', { headers: { authorization: '' } })).status,
    401,
  );
  for (const header of ['x-session-id', 'x-user-request']) {
    assert.equal((await request('/homelab/services', { headers: { [header]: '' } })).status, 400);
  }
  assert.equal((await request('/homelab/services?service=custom_app')).status, 400);
  assert.equal((await request('/homelab/services', { method: 'POST', data: {} })).status, 405);
  assert.equal(calls, 0);
});

test('confirmation is durable, bound to exact action and consumed once under concurrent replay', async (t) => {
  const calls = [];
  const { request, state } = await fixture(t, async (tool, args) => {
    calls.push({ tool, args });
    return { restarted: true };
  });
  const pending = await request('/homelab/services/vaultwarden/restart', {
    method: 'POST',
    data: {},
  });
  assert.equal(pending.data.error, 'APPROVAL_REQUIRED');
  const id = pending.data.approvalId;
  assert.equal(calls.length, 0);
  assert.equal(
    (
      await request(`/approvals/${id}`, {
        method: 'POST',
        data: { approve: true, operator: 'alice' },
      })
    ).status,
    401,
  );
  assert.equal(
    (
      await request(`/approvals/${id}`, {
        admin: true,
        method: 'POST',
        data: { approve: true, operator: 'alice' },
      })
    ).status,
    200,
  );
  assert.equal(JSON.parse(readFileSync(`${state}/approvals/${id}.json`)).status, 'APPROVED');
  assert.equal(
    (
      await request('/flowforge/run', {
        method: 'POST',
        data: { workflow: 'fixture-workflow' },
        approval: id,
      })
    ).status,
    403,
  );
  const results = await Promise.all(
    [1, 2].map(() =>
      request('/homelab/services/vaultwarden/restart', { method: 'POST', data: {}, approval: id }),
    ),
  );
  assert.deepEqual(results.map((r) => r.status).sort(), [200, 403]);
  assert.equal(calls.length, 1);
  assert.equal(JSON.parse(readFileSync(`${state}/approvals/${id}.json`)).status, 'DONE');
  const records = readFileSync(`${state}/audit.jsonl`, 'utf8').trim().split('\n').map(JSON.parse);
  assert.ok(records.some((r) => r.approvedByUser && r.durationMs >= 0));
  assert.ok(records.some((r) => r.userRequest === 'Sprawdź usługę'));
});

test('approved decisions survive restart, and rejected/expired decisions fail closed', async (t) => {
  const { request, state } = await fixture(t, async () => ({}));
  const pending = async () =>
    (await request('/homelab/services/vaultwarden/restart', { method: 'POST', data: {} })).data
      .approvalId;
  const rejected = await pending();
  await request(`/approvals/${rejected}`, {
    admin: true,
    method: 'POST',
    data: { approve: false, operator: 'alice' },
  });
  assert.equal(
    (
      await request('/homelab/services/vaultwarden/restart', {
        method: 'POST',
        data: {},
        approval: rejected,
      })
    ).status,
    403,
  );
  const approved = await pending();
  await request(`/approvals/${approved}`, {
    admin: true,
    method: 'POST',
    data: { approve: true, operator: 'alice' },
  });
  let calls = 0;
  const fresh = createGateway({
    env,
    policy,
    state,
    execute: async () => {
      calls++;
      return {};
    },
  });
  await fresh.invoke(
    'homelab.restartService',
    { service: 'vaultwarden' },
    { sessionId: 'session-1', userRequest: 'restart' },
    approved,
  );
  assert.equal(calls, 1);
  const expired = await pending();
  const path = `${state}/approvals/${expired}.json`;
  const record = JSON.parse(readFileSync(path));
  record.status = 'APPROVED';
  record.expiresAt = Date.now() - 1;
  writeFileSync(path, JSON.stringify(record));
  await assert.rejects(
    fresh.invoke(
      'homelab.restartService',
      { service: 'vaultwarden' },
      { sessionId: 'session-1', userRequest: 'restart' },
      expired,
    ),
    /INVALID_APPROVAL/,
  );
  assert.equal(calls, 1);
});

test('an unavailable audit sink prevents an AUTO_SAFE side effect', async (t) => {
  let calls = 0;
  const { request, state } = await fixture(t, async () => {
    calls++;
    return {};
  });
  mkdirSync(`${state}/audit.jsonl`);
  const result = await request('/homelab/services/homepage/restart', { method: 'POST', data: {} });
  assert.equal(result.status, 503);
  assert.equal(result.data.error, 'AUDIT_UNAVAILABLE');
  assert.equal(calls, 0);
});

test('safe operations and structured failures are audited; secrets are redacted', async (t) => {
  const { request, state } = await fixture(t, async (tool) => {
    if (tool === 'knowledge.search') {
      throw new Failure('KNOWLEDGE_FAILED', 502);
    }
    return { password: 'hidden', logs: `token=hidden\nBearer private\n${env.GATEWAY_TOKEN}` };
  });
  const restart = await request('/homelab/services/homepage/restart', { method: 'POST', data: {} });
  assert.equal(restart.data.success, true);
  assert.ok(!JSON.stringify(restart.data).includes('hidden'));
  assert.ok(!JSON.stringify(restart.data).includes(env.GATEWAY_TOKEN));
  const failed = await request('/knowledge/search', {
    method: 'POST',
    data: { query: 'find token=private', project: 'mentory' },
  });
  assert.equal(failed.status, 502);
  assert.equal(failed.data.error, 'KNOWLEDGE_FAILED');
  const audit = readFileSync(`${state}/audit.jsonl`, 'utf8');
  assert.ok(!audit.includes('private'));
  assert.ok(audit.includes('"resultStatus":"failed"'));
});

test('invalid input cannot reach upstream executors', async (t) => {
  let calls = 0;
  const { request } = await fixture(t, async () => {
    calls++;
    return {};
  });
  for (const path of [
    '/homelab/services/vaultwarden/logs?lines=1000',
    '/homelab/services/vaultwarden/logs?lines=NaN',
    '/homelab/services/vaultwarden/logs?since=yesterday',
    '/homelab/services/vaultwarden/logs?command=rm',
  ]) {
    assert.equal((await request(path)).status, 400);
  }
  assert.equal(
    (
      await request('/homelab/services/vaultwarden/restart', {
        method: 'POST',
        data: { approvedByUser: true },
      })
    ).status,
    400,
  );
  assert.equal(
    (
      await request('/knowledge/search', {
        method: 'POST',
        data: { query: 'x', project: 'mentory', limit: -1 },
      })
    ).status,
    400,
  );
  assert.equal(
    (
      await request('/knowledge/search', {
        method: 'POST',
        data: { query: 'x'.repeat(70000), project: 'mentory' },
      })
    ).status,
    413,
  );
  assert.equal(calls, 0);
});

test('broker limits Docker API surface, strips inspect secrets and redacts configured log secrets', async (t) => {
  const seen = [];
  const request = async (path, method) => {
    seen.push({ path, method });
    if (path.endsWith('/json')) {
      return Buffer.from(
        JSON.stringify({
          State: { Status: 'running', Running: true, Health: { Status: 'healthy' } },
          Config: { Tty: true, Env: ['PASSWORD=veryprivatevalue'] },
        }),
      );
    }
    if (path.includes('/logs?')) {
      return Buffer.from('password=veryprivatevalue\nstandalone veryprivatevalue');
    }
    return Buffer.alloc(0);
  };
  const server = createBroker(env, policy, request);
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const call = async (tool, args) => {
    const res = await fetch(`http://127.0.0.1:${server.address().port}/execute`, {
      method: 'POST',
      headers: { authorization: `Bearer ${env.BROKER_TOKEN}`, 'content-type': 'application/json' },
      body: JSON.stringify({ tool, arguments: args }),
    });
    return { status: res.status, data: await res.json() };
  };
  const info = await call('homelab.inspectService', { service: 'vaultwarden' });
  assert.equal(info.data.health, 'healthy');
  assert.ok(!JSON.stringify(info.data).includes('Config'));
  assert.ok(
    !JSON.stringify(
      (await call('homelab.getLogs', { service: 'vaultwarden', lines: 10 })).data,
    ).includes('veryprivatevalue'),
  );
  assert.equal((await call('homelab.restartService', { service: 'caddy' })).status, 403);
  assert.equal((await call('homelab.inspectService', { service: '../etc' })).status, 403);
  assert.equal((await call('flowforge.run', { workflow: 'shell' })).status, 404);
  assert.equal((await call('homelab.listServices', {})).status, 404);
  assert.equal(seen.length, 3);
});

test('Docker multiplex logs are decoded and malformed frames rejected', () => {
  const header = Buffer.alloc(8);
  header[0] = 1;
  header.writeUInt32BE(5, 4);
  assert.equal(decodeLogs(Buffer.concat([header, Buffer.from('hello')]), false), 'hello');
  assert.throws(() => decodeLogs(header, false), /INVALID_DOCKER_LOGS/);
});

test('workflow discovery and missing backend fail honestly without executing a substitute', async () => {
  const execute = executor({}, policy);
  assert.deepEqual(await execute('flowforge.listWorkflows', {}), {
    workflows: [{ name: 'fixture-workflow', permission: 'CONFIRM' }],
  });
  await assert.rejects(
    execute('flowforge.run', { workflow: 'fixture-workflow' }),
    /FLOWFORGE_NOT_CONFIGURED/,
  );
  assert.throws(
    () => operation('flowforge.run', { workflow: 'arbitrary' }, policy),
    /WORKFLOW_NOT_ALLOWED/,
  );
});

test('redaction removes bearer values, sensitive fields and private key blocks', () => {
  const value = redact({
    apiKey: 'private',
    nested: [
      'Authorization=private',
      'Bearer private',
      '-----BEGIN PRIVATE KEY-----\nprivate\n-----END PRIVATE KEY-----',
    ],
  });
  assert.ok(!JSON.stringify(value).includes('private'));
});

test('operator execution uses exact stored action and records verified Matrix evidence', async (t) => {
  const calls = [];
  const { request, state } = await fixture(t, async (tool, args) => {
    calls.push({ tool, args });
    return { restarted: true };
  });
  const { data } = await request('/homelab/services/vaultwarden/restart', {
    method: 'POST',
    data: {},
  });
  const id = data.approvalId;
  assert.equal(
    (await request(`/approvals/${id}/execute`, { method: 'POST', data: {} })).status,
    401,
  );
  await request(`/approvals/${id}`, {
    admin: true,
    method: 'POST',
    data: {
      approve: true,
      operator: '@owner:server',
      matrixEventId: '$decision',
      matrixRoomId: '!room:server',
      promptEventId: '$prompt',
    },
  });
  assert.equal(
    (await request(`/approvals/${id}/execute`, { admin: true, method: 'POST', data: {} })).data
      .success,
    true,
  );
  assert.deepEqual(calls, [{ tool: 'homelab.restartService', args: { service: 'vaultwarden' } }]);
  assert.equal((await request(`/approvals/${id}`, { admin: true })).data.status, 'DONE');
  assert.equal(
    (await request(`/approvals/${id}/execute`, { admin: true, method: 'POST', data: {} })).status,
    403,
  );
  assert.equal(calls.length, 1);
  const audit = readFileSync(`${state}/audit.jsonl`, 'utf8');
  assert.ok(audit.includes('"matrixEventId":"$decision"'));
});

test('Telegram evidence is validated and retained while exact stored execution stays single-use', async (t) => {
  const calls = [];
  const { request, state } = await fixture(t, async (tool, args) => {
    calls.push({ tool, args });
    return { restarted: true };
  });
  const { data } = await request('/homelab/services/vaultwarden/restart', {
    method: 'POST',
    data: {},
  });
  const id = data.approvalId;
  const decision = {
    approve: true,
    operator: 'telegram:123456',
    telegramUpdateId: '42',
    telegramChatId: '123456',
    telegramPromptMessageId: '10',
  };
  for (const invalid of [
    { ...decision, telegramUpdateId: undefined },
    { ...decision, telegramChatId: '-123' },
    { ...decision, telegramPromptMessageId: 'not-a-message' },
    { ...decision, matrixEventId: '$event', matrixRoomId: '!room', promptEventId: '$prompt' },
  ]) {
    assert.equal(
      (
        await request(`/approvals/${id}`, {
          admin: true,
          method: 'POST',
          data: invalid,
        })
      ).status,
      400,
    );
  }
  assert.equal(
    (
      await request(`/approvals/${id}`, {
        admin: true,
        method: 'POST',
        data: decision,
      })
    ).status,
    200,
  );
  assert.deepEqual((await request(`/approvals/${id}`, { admin: true })).data.decision, decision);
  await request(`/approvals/${id}/execute`, { admin: true, method: 'POST', data: {} });
  assert.equal(
    (
      await request(`/approvals/${id}/execute`, {
        admin: true,
        method: 'POST',
        data: {},
      })
    ).status,
    403,
  );
  assert.deepEqual(calls, [{ tool: 'homelab.restartService', args: { service: 'vaultwarden' } }]);
  assert.ok(readFileSync(`${state}/audit.jsonl`, 'utf8').includes('"telegramUpdateId":"42"'));
});

test('task-analysis requires a concrete Mentory task and immutable task content hash', () => {
  const planningPolicy = { ...policy, workflows: { 'task-analysis': { permission: 'CONFIRM' } } };
  assert.throws(
    () =>
      operation(
        'flowforge.run',
        { workflow: 'task-analysis', input: { project: 'mentory', task_id: 'test' } },
        planningPolicy,
      ),
    /INVALID_INPUT/,
  );
  assert.equal(
    operation(
      'flowforge.run',
      {
        workflow: 'task-analysis',
        input: {
          project: 'mentory',
          task_id: 'test',
          task_sha256: 'a'.repeat(64),
          context: 'retrieved evidence',
        },
      },
      planningPolicy,
    ),
    'CONFIRM',
  );
  assert.equal(operation('flowforge.listTasks', {}, planningPolicy), 'READ');
  assert.equal(
    operation(
      'flowforge.getRun',
      { run_id: '12345678-1234-1234-1234-123456789abc' },
      planningPolicy,
    ),
    'READ',
  );
});

test('model reads relay decisions and retained outcomes without executing or changing approvals', async (t) => {
  let calls = 0;
  const { request, state } = await fixture(t, async () => {
    calls++;
    return { restarted: true, note: env.BROKER_TOKEN };
  });
  const created = await request('/homelab/services/vaultwarden/restart', {
    method: 'POST',
    data: {},
  });
  const id = created.data.approvalId;
  const route = `/approval-status/${id}`;
  assert.equal((await request(route)).data.data.status, 'PENDING');
  assert.equal((await request(route, { headers: { 'x-session-id': 'other' } })).status, 404);
  assert.equal((await request(route, { token: 'invalid' })).status, 401);
  assert.equal((await request(route, { token: env.APPROVER_TOKEN })).status, 401);
  assert.equal((await request(route, { method: 'POST', data: { approve: true } })).status, 405);
  assert.equal((await request(route + '/execute', { method: 'POST', data: {} })).status, 405);
  assert.equal((await request(route + '?execute=true')).status, 400);
  assert.equal((await request('/approval-status/not-an-id')).status, 400);
  assert.equal(
    (await request('/approval-status/00000000-0000-0000-0000-000000000000')).status,
    404,
  );
  assert.equal((await request(`/approvals/${id}`)).status, 401);
  assert.equal(
    (await request(`/approvals/${id}/execute`, { method: 'POST', data: {} })).status,
    401,
  );
  assert.equal(calls, 0);
  await request(`/approvals/${id}`, {
    admin: true,
    method: 'POST',
    data: {
      approve: true,
      operator: 'fixture',
      telegramUpdateId: '1',
      telegramChatId: '2',
      telegramPromptMessageId: '3',
    },
  });
  const approved = (await request(route)).data.data;
  assert.equal(approved.status, 'APPROVED');
  assert.equal(approved.approved, true);
  assert.equal(calls, 0);
  await request(`/approvals/${id}/execute`, { admin: true, method: 'POST', data: {} });
  const done = (await request(route)).data.data;
  assert.equal(done.status, 'DONE');
  assert.equal(done.outcome.data.restarted, true);
  assert.ok(!JSON.stringify(done).includes(env.BROKER_TOKEN));
  assert.deepEqual(Object.keys(done).sort(), [
    'approvalId',
    'approved',
    'expiresAt',
    'outcome',
    'status',
    'storedStatus',
    'tool',
  ]);
  assert.equal(calls, 1);
  const path = `${state}/approvals/${id}.json`;
  const record = JSON.parse(readFileSync(path));
  // Retained records are projected without migration, mutation, or upstream calls.
  for (const status of [
    'PENDING',
    'APPROVED',
    'REJECTED',
    'CONSUMED',
    'DONE',
    'FAILED',
    'UNCERTAIN',
  ]) {
    const retained = { ...record, status, expiresAt: Date.now() - 1 };
    writeFileSync(path, JSON.stringify(retained));
    const before = readFileSync(path, 'utf8');
    const result = (await request(route)).data.data;
    assert.equal(result.status, ['PENDING', 'APPROVED'].includes(status) ? 'EXPIRED' : status);
    assert.equal(result.storedStatus, status);
    assert.equal(readFileSync(path, 'utf8'), before);
  }
  assert.equal(calls, 1);
  assert.equal(readdirSync(`${state}/approvals`).length, 1);
  assert.ok(readFileSync(`${state}/audit.jsonl`, 'utf8').includes('approval.getStatus'));
});

test('model sees a relay rejection without resubmitting the action', async (t) => {
  const { request } = await fixture(t, async () => assert.fail('must not execute'));
  const { data } = await request('/homelab/services/vaultwarden/restart', {
    method: 'POST',
    data: {},
  });
  await request(`/approvals/${data.approvalId}`, {
    admin: true,
    method: 'POST',
    data: { approve: false, operator: 'fixture' },
  });
  const result = (await request(`/approval-status/${data.approvalId}`)).data.data;
  assert.equal(result.status, 'REJECTED');
  assert.equal(result.approved, false);
  assert.equal(result.outcome, undefined);
});

test('production execution requires exact task/hash and confirmation policy', () => {
  const configured = { ...policy, workflows: { 'task-execution': { permission: 'CONFIRM' } } };
  const input = { project: 'mentory', task_id: 'f11-d1', task_sha256: 'a'.repeat(64) };
  assert.equal(
    operation('flowforge.run', { workflow: 'task-execution', input }, configured),
    'CONFIRM',
  );
  for (const invalid of [
    { ...input, project: 'other' },
    { ...input, task_sha256: 'invalid' },
    { ...input, context: 'not accepted' },
    { ...input, command: 'anything' },
    { ...input, max_tasks: 100 },
    ...[null, 0, 1, 'true', 'false', [], {}].map((fresh_session) => ({ ...input, fresh_session })),
  ]) {
    assert.throws(() =>
      operation('flowforge.run', { workflow: 'task-execution', input: invalid }, configured),
    );
  }
  assert.throws(() =>
    operation(
      'flowforge.run',
      { workflow: 'task-execution', input },
      { ...configured, workflows: { 'task-execution': { permission: 'AUTO_SAFE' } } },
    ),
  );
});

test('full execution consumes one exact approval and supports prefixed run status', async (t) => {
  const calls = [];
  const id = 'execution-12345678-1234-1234-1234-123456789abc';
  const configured = { ...policy, workflows: { 'task-execution': { permission: 'CONFIRM' } } };
  const { request } = await fixture(
    t,
    async (tool, args) => {
      calls.push({ tool, args });
      return tool === 'flowforge.run'
        ? { success: true, run_id: id, workflow: 'task-execution', status: 'RUNNING' }
        : { run_id: id, workflow: 'task-execution', status: 'DONE', completed: 1, failed: 0 };
    },
    configured,
  );
  const proposed = await request('/flowforge/run', {
    method: 'POST',
    data: {
      workflow: 'task-execution',
      input: { project: 'mentory', task_id: 'f11-d1', task_sha256: 'b'.repeat(64) },
    },
  });
  assert.equal(proposed.data.error, 'APPROVAL_REQUIRED');
  assert.equal(calls.length, 0);
  const approval = proposed.data.approvalId;
  await request(`/approvals/${approval}`, {
    admin: true,
    method: 'POST',
    data: { approve: true, operator: 'test-only' },
  });
  const started = await request(`/approvals/${approval}/execute`, {
    admin: true,
    method: 'POST',
    data: {},
  });
  assert.equal(started.data.data.run_id, id);
  assert.equal(
    (await request(`/approvals/${approval}/execute`, { admin: true, method: 'POST', data: {} }))
      .status,
    403,
  );
  assert.equal(
    (await request(`/approvals/${approval}/workflow`, { admin: true })).data.data.status,
    'DONE',
  );
  assert.equal((await request(`/flowforge/runs/${id}`)).data.data.status, 'DONE');
  assert.equal(calls.filter((c) => c.tool === 'flowforge.run').length, 1);
});

test('fresh execution approval binds every argument and session, expires, and cannot replay', async (t) => {
  const calls = [];
  const configured = { ...policy, workflows: { 'task-execution': { permission: 'CONFIRM' } } };
  const { request, state } = await fixture(
    t,
    async (_tool, args) => {
      calls.push(args);
      return {
        success: true,
        run_id: 'execution-12345678-1234-1234-1234-123456789abc',
        status: 'RUNNING',
      };
    },
    configured,
  );
  const data = {
    workflow: 'task-execution',
    input: {
      project: 'mentory',
      task_id: 'failed-fixture',
      task_sha256: 'a'.repeat(64),
      fresh_session: true,
    },
  };
  const proposed = await request('/flowforge/run', { method: 'POST', data });
  assert.equal(proposed.data.error, 'APPROVAL_REQUIRED');
  const approval = proposed.data.approvalId;
  assert.equal(calls.length, 0);
  assert.equal(
    (
      await request('/flowforge/run', {
        method: 'POST',
        data,
        approval: '00000000-0000-0000-0000-000000000000',
      })
    ).status,
    404,
  );
  assert.equal((await request('/flowforge/run', { method: 'POST', data, approval })).status, 403);
  await request(`/approvals/${approval}`, {
    admin: true,
    method: 'POST',
    data: { approve: true, operator: 'fixture' },
  });
  for (const changed of [
    { ...data, input: { ...data.input, fresh_session: false } },
    { ...data, input: { ...data.input, task_id: 'another' } },
    { ...data, input: { ...data.input, task_sha256: 'b'.repeat(64) } },
  ]) {
    const response = await request('/flowforge/run', { method: 'POST', data: changed, approval });
    assert.equal(response.status, 403);
    assert.equal(response.data.error, 'INVALID_APPROVAL');
  }
  assert.equal(
    (
      await request('/flowforge/run', {
        method: 'POST',
        data,
        approval,
        headers: { 'x-session-id': 'different-session' },
      })
    ).status,
    403,
  );
  assert.equal(calls.length, 0);
  const path = `${state}/approvals/${approval}.json`;
  const stored = JSON.parse(readFileSync(path));
  assert.deepEqual(stored.arguments, data);
  writeFileSync(path, JSON.stringify({ ...stored, expiresAt: 0 }));
  assert.equal((await request('/flowforge/run', { method: 'POST', data, approval })).status, 403);
  writeFileSync(path, JSON.stringify(stored));
  const accepted = await request(`/approvals/${approval}/execute`, {
    admin: true,
    method: 'POST',
    data: {},
  });
  assert.equal(accepted.data.data.status, 'RUNNING');
  assert.deepEqual(calls, [data]);
  assert.equal((await request('/flowforge/run', { method: 'POST', data, approval })).status, 403);
  assert.equal(
    (await request(`/approvals/${approval}/execute`, { admin: true, method: 'POST', data: {} }))
      .status,
    403,
  );
  assert.equal(calls.length, 1);
});

test('execution dispatch uses its independent internal service and token', async (t) => {
  const received = [];
  const server = http.createServer(async (req, res) => {
    let body = '';
    for await (const chunk of req) {
      body += chunk;
    }
    received.push({ path: req.url, token: req.headers.authorization, body });
    res.setHeader('content-type', 'application/json');
    res.end(
      JSON.stringify({
        success: true,
        api_version: 2,
        run_id: 'execution-12345678-1234-1234-1234-123456789abc',
      }),
    );
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const execute = executor(
    {
      FLOWFORGE_EXECUTION_URL: `http://127.0.0.1:${server.address().port}`,
      FLOWFORGE_EXECUTION_TOKEN: 'execution-token',
    },
    policy,
  );
  await assert.rejects(
    execute('flowforge.run', {
      workflow: 'task-execution',
      input: {},
    }),
    /EXECUTION_CLAIM_REQUIRED/,
  );
  await execute(
    'flowforge.run',
    {
      workflow: 'task-execution',
      input: {
        project: 'mentory',
        task_id: 'one',
        task_sha256: 'a'.repeat(64),
        fresh_session: true,
      },
    },
    { request_id: '12345678-1234-1234-1234-123456789abc' },
  );
  await execute('flowforge.getRun', { run_id: 'execution-12345678-1234-1234-1234-123456789abc' });
  assert.deepEqual(
    received.map((x) => x.token),
    ['Bearer execution-token', 'Bearer execution-token', 'Bearer execution-token'],
  );
  assert.deepEqual(
    received.map((x) => x.path),
    ['/health', '/run', '/runs/execution-12345678-1234-1234-1234-123456789abc'],
  );
  assert.equal(JSON.parse(received[1].body).input.fresh_session, true);
  assert.equal(JSON.parse(received[1].body).request_id, '12345678-1234-1234-1234-123456789abc');
});

test('execution lost response retains consumed claim and deterministic read identity without replay', async (t) => {
  const configured = { ...policy, workflows: { 'task-execution': { permission: 'CONFIRM' } } };
  let dispatches = 0;
  const f = await fixture(
    t,
    async (tool, args, submission) => {
      if (tool === 'flowforge.getRun') {
        return { run_id: args.run_id, workflow: 'task-execution', status: 'DONE' };
      }
      dispatches++;
      const stored = JSON.parse(readFileSync(`${state}/approvals/${submission.request_id}.json`));
      assert.equal(stored.status, 'CONSUMED');
      assert.equal(stored.submission.run_id, `execution-${stored.id}`);
      assert.ok(readFileSync(`${state}/audit.jsonl`, 'utf8').includes('execution_started'));
      throw new Error('lost response after acceptance');
    },
    configured,
  );
  const state = f.state;
  const proposed = await f.request('/flowforge/run', {
    method: 'POST',
    data: {
      workflow: 'task-execution',
      input: { project: 'mentory', task_id: 'one', task_sha256: 'a'.repeat(64) },
    },
  });
  const id = proposed.data.approvalId;
  await f.request(`/approvals/${id}`, {
    admin: true,
    method: 'POST',
    data: { approve: true, operator: 'fixture' },
  });
  const response = await f.request(`/approvals/${id}/execute`, {
    admin: true,
    method: 'POST',
    data: {},
  });
  assert.equal(response.data.error, 'EXECUTION_SUBMISSION_UNCERTAIN');
  assert.equal(response.data.data.run_id, `execution-${id}`);
  assert.equal((await f.request(`/approvals/${id}`, { admin: true })).data.status, 'UNCERTAIN');
  assert.equal(
    (await f.request(`/approvals/${id}/workflow`, { admin: true })).data.data.status,
    'DONE',
  );
  assert.equal(
    (await f.request(`/approvals/${id}/execute`, { admin: true, method: 'POST', data: {} })).status,
    403,
  );
  assert.equal(dispatches, 1);
  // Crash after consuming but before saving an outcome still permits read-only lookup.
  const path = `${state}/approvals/${id}.json`;
  const stored = JSON.parse(readFileSync(path));
  delete stored.outcome;
  stored.status = 'CONSUMED';
  writeFileSync(path, JSON.stringify(stored));
  assert.equal(
    (await f.request(`/approvals/${id}/workflow`, { admin: true })).data.data.status,
    'DONE',
  );
  assert.equal(dispatches, 1);
});

test('execution client refuses old service capabilities before posting', async (t) => {
  const methods = [];
  const server = http.createServer((req, res) => {
    methods.push(req.method);
    res.setHeader('content-type', 'application/json');
    res.end(JSON.stringify({ success: true }));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const execute = executor(
    {
      FLOWFORGE_EXECUTION_URL: `http://127.0.0.1:${server.address().port}`,
      FLOWFORGE_EXECUTION_TOKEN: 'fixture',
    },
    policy,
  );
  await assert.rejects(
    execute(
      'flowforge.run',
      { workflow: 'task-execution', input: {} },
      { request_id: '12345678-1234-1234-1234-123456789abc' },
    ),
    /EXECUTION_API_INCOMPATIBLE/,
  );
  assert.deepEqual(methods, ['GET']);
});

test('FlowForge explicit rejection and uncertain 5xx have distinct durable outcomes', async (t) => {
  for (const upstreamStatus of [409, 503]) {
    await t.test(String(upstreamStatus), async (t) => {
      let posts = 0;
      const backend = http.createServer((req, res) => {
        res.setHeader('content-type', 'application/json');
        if (req.url === '/health') {
          res.end(JSON.stringify({ api_version: 2 }));
          return;
        }
        posts++;
        res.statusCode = upstreamStatus;
        res.end(JSON.stringify({ error: 'PRIVATE_UPSTREAM_TEXT_MUST_NOT_LEAK' }));
      });
      await new Promise((resolve) => backend.listen(0, '127.0.0.1', resolve));
      t.after(() => new Promise((resolve) => backend.close(resolve)));
      const configured = { ...policy, workflows: { 'task-execution': { permission: 'CONFIRM' } } };
      const execute = executor(
        {
          FLOWFORGE_EXECUTION_URL: `http://127.0.0.1:${backend.address().port}`,
          FLOWFORGE_EXECUTION_TOKEN: 'fixture',
        },
        configured,
      );
      const { request, state } = await fixture(t, execute, configured);
      const proposed = await request('/flowforge/run', {
        method: 'POST',
        data: {
          workflow: 'task-execution',
          input: { project: 'mentory', task_id: 'one', task_sha256: 'a'.repeat(64) },
        },
      });
      const approval = proposed.data.approvalId;
      await request(`/approvals/${approval}`, {
        admin: true,
        method: 'POST',
        data: { approve: true, operator: 'fixture' },
      });
      const result = await request(`/approvals/${approval}/execute`, {
        admin: true,
        method: 'POST',
        data: {},
      });
      const stored = JSON.parse(readFileSync(`${state}/approvals/${approval}.json`));
      if (upstreamStatus === 409) {
        assert.equal(result.status, 409);
        assert.equal(result.data.error, 'EXECUTION_REQUEST_REJECTED');
        assert.equal(stored.status, 'FAILED');
        assert.equal(stored.submission.status, 'rejected');
        assert.equal(
          (await request(`/approvals/${approval}/workflow`, { admin: true })).status,
          404,
        );
      } else {
        assert.equal(result.data.error, 'EXECUTION_SUBMISSION_UNCERTAIN');
        assert.equal(stored.status, 'UNCERTAIN');
        assert.equal(stored.submission.run_id, `execution-${approval}`);
      }
      assert.equal(
        (await request(`/approvals/${approval}/execute`, { admin: true, method: 'POST', data: {} }))
          .status,
        403,
      );
      assert.equal(posts, 1);
      assert.ok(!JSON.stringify(result.data).includes('PRIVATE_UPSTREAM_TEXT'));
      assert.ok(!readFileSync(`${state}/audit.jsonl`, 'utf8').includes('PRIVATE_UPSTREAM_TEXT'));
    });
  }
});
