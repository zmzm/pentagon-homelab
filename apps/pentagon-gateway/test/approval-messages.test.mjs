import test from 'node:test';
import assert from 'node:assert/strict';
import {
  workflowDelivery,
  workflowFallback,
  restartResultText,
  compactApprovalResult,
} from '../src/approval-messages.mjs';

test('workflow snapshot preserves its initial persisted fields and plan order', () => {
  const run = {
    status: 'DONE',
    task_id: 'TASK-12',
    run_id: 'run',
    outputs: {
      'grounded-plan.md': 'Grounded',
      'runner.log': 'Private',
      'concept-plan.md': 'Concept',
    },
  };
  const original = structuredClone(run);
  assert.deepEqual(workflowDelivery(run), {
    task: 'TASK-12',
    runId: 'run',
    outcome: 'DONE',
    status: 'pending',
    notice: {
      body: 'FlowForge planning completed: task TASK-12, run run. Outcome: DONE. Available plans: concept-plan.md, grounded-plan.md.',
    },
    files: [
      { name: 'concept-plan.md', text: 'Concept', uploadStatus: 'pending', uploadAttempts: 0 },
      { name: 'grounded-plan.md', text: 'Grounded', uploadStatus: 'pending', uploadAttempts: 0 },
    ],
  });
  assert.deepEqual(run, original);
});

test('missing outputs retain the exact empty snapshot and missing-plan fallback', () => {
  const delivery = workflowDelivery({ status: 'DONE' });
  assert.deepEqual(delivery, {
    task: 'unknown',
    runId: 'unknown',
    outcome: 'DONE',
    status: 'pending',
    notice: {
      body: 'FlowForge planning completed: task unknown, run unknown. Outcome: DONE. Available plans: none.',
    },
    files: [],
  });
  assert.deepEqual(workflowFallback(delivery), {
    body:
      'FlowForge attachment delivery incomplete: task unknown, run unknown. Undelivered files: none.' +
      ' Not returned by gateway: concept-plan.md, grounded-plan.md.' +
      ' Bounded text fallback follows. Full available sanitized plans are retained in relay state; uncertain uploads require operator review.',
  });
});

test('workflow labels replace control characters before applying the existing character limit', () => {
  const delivery = workflowDelivery({
    status: 'DONE',
    task_id: 'task\r\n\t' + 'x'.repeat(100),
    run_id: 42,
  });
  assert.equal(delivery.task, 'task   ' + 'x'.repeat(93));
  assert.equal(delivery.runId, '42');
  assert.equal(
    delivery.notice.body,
    `FlowForge planning completed: task ${'task   ' + 'x'.repeat(93)}, run 42. Outcome: DONE. Available plans: none.`,
  );
});

test('failure notices preserve code filtering and omit outputs from the snapshot', () => {
  for (const error of [
    'INTERRUPTED_REVIEW_REQUIRED',
    'A' + 'X'.repeat(79),
    undefined,
    '',
    'lowercase',
    '1INVALID',
    'INVALID-CODE',
    'A'.repeat(81),
    'Private traceback\nsecret',
  ]) {
    const expected =
      error === 'INTERRUPTED_REVIEW_REQUIRED' || error === 'A' + 'X'.repeat(79)
        ? error
        : 'PLANNING_PIPELINE_FAILED';
    assert.deepEqual(
      workflowDelivery({
        status: 'FAILED',
        task_id: 'task',
        run_id: 'run',
        error,
        outputs: { 'concept-plan.md': 'Private' },
      }),
      {
        task: 'task',
        runId: 'run',
        outcome: 'FAILED',
        status: 'pending',
        notice: {
          body: `FlowForge planning failed: task task, run run. Outcome: FAILED. Error: ${expected}.`,
        },
        files: [],
      },
    );
  }
});

test('fallback truncates each pending plan at 3000 UTF-8 bytes without splitting a code point', () => {
  for (const [text, excerpt, truncated] of [
    ['ż'.repeat(1499) + '🧭tail', 'ż'.repeat(1499), true],
    ['🧭'.repeat(750) + 'ż', '🧭'.repeat(750), true],
    ['ż'.repeat(1500), 'ż'.repeat(1500), false],
  ]) {
    const delivery = {
      task: 'task',
      runId: 'run',
      files: [
        { name: 'concept-plan.md', text },
        { name: 'grounded-plan.md', text },
      ],
    };
    const original = structuredClone(delivery);
    const section = (name) =>
      `\n\n${name}\n${excerpt}${truncated ? '\n[Truncated; full sanitized plan retained in relay state.]' : ''}`;
    assert.deepEqual(workflowFallback(delivery), {
      body:
        'FlowForge attachment delivery incomplete: task task, run run. Undelivered files: concept-plan.md, grounded-plan.md.' +
        ' Bounded text fallback follows. Full available sanitized plans are retained in relay state; uncertain uploads require operator review.' +
        section('concept-plan.md') +
        section('grounded-plan.md'),
    });
    assert.deepEqual(delivery, original);
  }
});

test('uncertain restart messages take precedence over verification and allow an absent outcome', () => {
  for (const record of [
    { status: 'UNCERTAIN', arguments: { service: 'app' } },
    {
      status: 'DONE',
      arguments: { service: 'app' },
      outcome: {
        data: {
          restart: { status: 'uncertain' },
          verification: { status: 'healthy' },
        },
      },
    },
  ]) {
    assert.equal(
      restartResultText('approval-id', record),
      'Approval approval-id: app restart outcome is uncertain. Inspect safely; do not retry automatically.',
    );
  }
});

test('unknown or missing restart verification retains the unavailable message', () => {
  for (const verification of [undefined, { status: 'unknown' }]) {
    assert.equal(
      restartResultText('approval-id', {
        arguments: { service: 'app' },
        outcome: { data: { verification } },
      }),
      'Approval approval-id: Docker acknowledged the app restart. Container verification is unavailable. Docker state only; application recovery and external reachability were not checked.',
    );
  }
});

test('compact restart results preserve verification limits and never mark unhealthy or uncertain restarts successful', () => {
  for (const status of [
    'healthy',
    'running_no_healthcheck',
    'unhealthy',
    'stopped',
    'starting_timeout',
    'unavailable',
    'unknown',
  ]) {
    const record = {
      tool: 'homelab.restartService',
      status: 'DONE',
      arguments: { service: 'app' },
      outcome: { data: { restart: { status: 'acknowledged' }, verification: { status } } },
    };
    const message = compactApprovalResult('id', record);
    assert.ok(message.body.startsWith('Restart acknowledged by Docker'));
    assert.ok(
      message.body.includes('application recovery and external reachability were not checked'),
    );
    assert.ok(!message.body.includes('✅'));
    if (status === 'unhealthy') {
      assert.ok(message.body.includes('running but unhealthy'));
    }
    if (status === 'unknown') {
      assert.ok(message.body.includes('verification is unavailable'));
    }
    record.status = 'UNCERTAIN';
    const uncertain = compactApprovalResult('id', record);
    assert.ok(uncertain.body.startsWith('⚠️ Restart outcome uncertain'));
    assert.ok(uncertain.body.includes('do not retry automatically'));
    assert.ok(!uncertain.body.includes('Docker reports healthy'));
  }
});

test('compact planning notices retain identifiers, outcome and filenames without interpreting them as HTML', () => {
  const done = workflowDelivery(
    {
      status: 'DONE',
      task_id: '<task>',
      run_id: 'run&1',
      outputs: { 'concept-plan.md': 'Concept', 'grounded-plan.md': 'Grounded' },
    },
    true,
  );
  assert.ok(done.notice.body.includes('Task: <task>\nRun: run&1\nOutcome: DONE'));
  assert.ok(done.notice.body.includes('concept-plan.md, grounded-plan.md'));
  assert.ok(done.notice.formatted_body.includes('&lt;task&gt;'));
  assert.ok(done.notice.formatted_body.includes('run&amp;1'));
  assert.ok(!done.notice.body.includes('✅'));
  const failed = workflowDelivery({ status: 'FAILED', error: '<script>secret</script>' }, true);
  assert.ok(failed.notice.body.includes('PLANNING_PIPELINE_FAILED'));
  assert.ok(!failed.notice.formatted_body.includes('secret'));
});

test('execution outcomes are distinct from planning attachments', () => {
  const delivery = workflowDelivery({
    workflow: 'task-execution',
    task_id: 'f11-d1',
    run_id: 'execution-test',
    status: 'DONE',
    completed: 1,
    failed: 0,
  });
  assert.equal(delivery.workflow, 'task-execution');
  assert.deepEqual(delivery.files, []);
  assert.match(delivery.notice.body, /execution completed/);
  assert.match(delivery.notice.body, /Completed: 1/);
  const failed = workflowDelivery({
    workflow: 'task-execution',
    task_id: 'f11-d1',
    run_id: 'execution-test',
    status: 'FAILED',
    completed: 0,
    failed: 1,
    error: 'EXECUTION_PIPELINE_FAILED',
  });
  assert.match(failed.notice.body, /execution failed/);
});

test('execution diagnostics are bounded structured context without arbitrary error text', () => {
  const run = {
    workflow: 'task-execution',
    task_id: 'fixture',
    run_id: 'execution-fixture',
    status: 'FAILED',
    error: 'EXECUTION_PIPELINE_FAILED',
    diagnostics: {
      failed_stage: 'execution',
      attempt_id: 'fixture-attempt',
      session_id: 'ses_fixture',
      terminal_category: 'pipeline_failed',
      summary: 'private-token',
      traceback: 'private-token',
      recent_tool_failure_categories: ['private-token', ...Array(12).fill('permission_denied')],
    },
  };
  const body = workflowDelivery(run).notice.body;
  for (const text of [
    'Failed stage: execution',
    'Attempt: fixture-attempt',
    'Session: ses_fixture',
    'Terminal category: pipeline_failed',
    'not a terminal cause',
    'EXECUTION_PIPELINE_FAILED',
  ]) {
    assert.ok(body.includes(text));
  }
  assert.equal(body.split('permission_denied').length - 1, 5);
  assert.ok(!body.includes('private-token'));
  const done = workflowDelivery({ ...run, status: 'DONE' }).notice.body;
  assert.match(done, /execution completed/);
  assert.ok(!done.includes('Terminal category'));
  assert.ok(!done.includes('Failed stage'));
  assert.match(done, /Recent tool errors/);
  const malformed = workflowDelivery({
    ...run,
    diagnostics: {
      failed_stage: 'private-token\nsecret',
      attempt_id: {},
      session_id: 'secret',
      terminal_category: 'private-token',
    },
  }).notice.body;
  assert.ok(!malformed.includes('private-token'));
});
