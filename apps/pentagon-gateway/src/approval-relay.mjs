import { restartResultText, compactApprovalResult, compactMessage } from './approval-messages.mjs';

// Stored-action reconciliation is independent of transport. Subclasses own delivery.
export class ApprovalRelay {
  constructor({
    users,
    gateway,
    state,
    save,
    now = Date.now,
    log = (entry) => process.stdout.write(JSON.stringify(entry) + '\n'),
  }) {
    Object.assign(this, { users, gateway, state, save, now, log });
    this.state.prompts ||= {};
  }
  async processOperation(id, stage, operation) {
    try {
      await operation();
    } catch {
      // Keep retry state and execution claims intact; never log upstream errors or payloads.
      this.log({
        timestamp: new Date(this.now()).toISOString(),
        event: 'approval_relay_operation_failed',
        code: 'APPROVAL_RELAY_OPERATION_FAILED',
        approvalId: id,
        stage,
      });
    }
  }
  async reconcile(id, prompt) {
    const record = await this.gateway('GET', `/approvals/${id}`);
    if (record.status === 'PENDING') {
      const decision = { ...prompt.decision };
      delete decision.id;
      await this.gateway('POST', `/approvals/${id}`, decision);
      return this.reconcile(id, prompt);
    }
    if (record.status === 'APPROVED') {
      // Claim once locally before the HTTP call. If delivery is ambiguous, read gateway state;
      // never blindly replay an execution request after a network failure.
      if (!prompt.executionAttempted) {
        prompt.executionAttempted = true;
        this.save(this.state);
        await this.gateway('POST', `/approvals/${id}/execute`, {});
      }
      return this.finish(id, prompt, await this.gateway('GET', `/approvals/${id}`));
    }
    return this.finish(id, prompt, record);
  }
  async finish(id, prompt, record) {
    const runId =
      record.outcome?.data?.run_id ||
      (record.submission?.status !== 'rejected' && record.submission?.run_id);
    let text;
    if (record.status === 'REJECTED') {
      text = `Rejected ${id}. No action was executed.`;
    } else if (
      record.tool === 'homelab.restartService' &&
      (record.status === 'UNCERTAIN' || record.outcome?.data?.restart)
    ) {
      text = restartResultText(id, record);
    } else if (['DONE', 'FAILED'].includes(record.status)) {
      text = `Approval ${id}: ${record.status}\n${JSON.stringify(record.outcome).slice(0, 10000)}`;
    } else if (record.expiresAt <= this.now()) {
      text = `Approval ${id} expired. No new execution was attempted.`;
    } else {
      text = `Approval ${id}: execution outcome is uncertain (${record.status}). Inspect safely; do not retry the action automatically.`;
    }
    if (record.tool === 'flowforge.run' && runId) {
      text =
        record.arguments?.workflow === 'task-execution'
          ? `FlowForge execution ${runId}: ${record.status === 'UNCERTAIN' || record.status === 'CONSUMED' ? 'submission unconfirmed' : 'submitted'}. I will read its result without submitting again.`
          : `Approved ${id}. FlowForge planning run ${runId} started. Only concept and grounded planning steps run; the source repository stays read-only. I will post the completed plans here.`;
    }
    if (prompt.presentation === 'compact-v1') {
      text =
        compactApprovalResult(id, record) ||
        compactMessage(
          record.expiresAt <= this.now() ? 'Approval expired' : '⚠️ Execution outcome uncertain',
          [text],
        );
    }
    await this.notify(id, 'result', text);
    if (record.tool === 'flowforge.run' && runId) {
      prompt.workflowPending = true;
    }
    prompt.finished = true;
    this.save(this.state);
  }
}
