"""Constrain Telegram model selection to named, session-only provider routes.

This adapter is version dependent, like telegram_policy. The offline installed-
image verifier must pass before rollout. Never expose the native model picker:
its callbacks can reach the commit path without the typed-command handler.
"""
import copy
from contextvars import ContextVar
import inspect
import os


CHOICES = {
    'glm': ('glm-5.3', 'zai'),
    'deepseek': ('deepseek-v4-flash', 'deepseek'),
    'deepseek-pro': ('deepseek-v4-pro', 'deepseek'),
}
HELP = ('Session model choices: /model glm, /model deepseek (Flash), '
        '/model deepseek-pro. These affect this chat only. '
        'Global settings, extra flags and the native picker are unavailable.')
_TYPED_SOURCE = ContextVar('telegram_model_typed_source', default=None)


def _telegram(source):
    return getattr(getattr(source, 'platform', None), 'value', None) == 'telegram'


def install(policy):
    from gateway.slash_commands_model import GatewayModelCommandsMixin

    original_handle = GatewayModelCommandsMixin._handle_model_command_locked
    original_commit = GatewayModelCommandsMixin._commit_model_switch_locked
    # Fail closed rather than silently wrapping an incompatible native API.
    if (tuple(inspect.signature(original_handle).parameters) != ('self', 'event')
            or tuple(inspect.signature(original_commit).parameters)
            != ('self', 'result', 'ctx', 'source', 'picker')):
        raise RuntimeError('Unsupported Hermes model command API')

    async def handle(self, event):
        if not _telegram(event.source):
            return await original_handle(self, event)
        if not policy.allows(event.source):
            return HELP
        choice = CHOICES.get(event.get_command_args().strip())
        if choice is None:
            return HELP
        model, provider = choice
        if provider == 'deepseek' and not os.environ.get('DEEPSEEK_API_KEY', '').strip():
            return 'DeepSeek is not configured yet. Your current model has been kept.'
        args = f'{model} --provider {provider} --session'
        rewritten = copy.copy(event)
        rewritten.text = '/model ' + args
        # Native event command normalization may consult more than text. Supply
        # the validated arguments directly without mutating the caller's event.
        rewritten.get_command_args = lambda: args
        token = _TYPED_SOURCE.set((event.source.user_id, event.source.chat_id))
        try:
            return await original_handle(self, rewritten)
        finally:
            _TYPED_SOURCE.reset(token)

    async def commit(self, result, ctx, *, source, picker):
        if _telegram(source):
            if (not policy.allows(source) or picker
                    or _TYPED_SOURCE.get() != (source.user_id, source.chat_id)
                    or getattr(ctx, 'persist_global', True)
                    or getattr(ctx, 'one_turn', True)
                    or getattr(ctx, 'reasoning_effort', None) != ''):
                return HELP
        return await original_commit(self, result, ctx, source=source, picker=picker)

    GatewayModelCommandsMixin._handle_model_command_locked = handle
    GatewayModelCommandsMixin._commit_model_switch_locked = commit
