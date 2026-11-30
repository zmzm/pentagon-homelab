"""Session-only model policy decisions; fixtures do not import Hermes or call APIs."""
from pathlib import Path
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

GUARD = Path(__file__).resolve().parents[1] / 'apps/hermes/runtime_guard'
sys.path.insert(0, str(GUARD))
import model_policy
from telegram_policy import TelegramPolicy


class ModelPolicyTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, {'DEEPSEEK_API_KEY': 'offline-fixture'})
        env.start()
        self.addCleanup(env.stop)
        self.calls = []
        calls = self.calls

        class Native:
            async def _handle_model_command_locked(self, event):
                calls.append(('handle', event.get_command_args(), event.text))
                if getattr(self, 'commit_during_handle', False):
                    return await self._commit_model_switch_locked('route',
                        SimpleNamespace(persist_global=False, one_turn=False, reasoning_effort=''),
                        source=event.source, picker=False)
                return 'handled'

            async def _commit_model_switch_locked(self, result, ctx, *, source, picker):
                calls.append(('commit', result))
                return 'committed'

        with patch.dict(sys.modules, {
                'gateway.slash_commands_model': SimpleNamespace(GatewayModelCommandsMixin=Native)}):
            model_policy.install(TelegramPolicy('123456'))
        self.native = Native()
        self.source = SimpleNamespace(platform=SimpleNamespace(value='telegram'),
                                      user_id='123456', chat_id='123456', chat_type='dm', is_bot=False)

    def event(self, args, source=None):
        return SimpleNamespace(source=source or self.source, text='/model ' + args,
                               get_command_args=lambda: args)

    async def test_named_routes_are_explicitly_session_only_and_do_not_mutate_event(self):
        for choice, (model, provider) in model_policy.CHOICES.items():
            event = self.event(choice)
            self.assertEqual(await self.native._handle_model_command_locked(event), 'handled')
            self.assertEqual(self.calls[-1][1], f'{model} --provider {provider} --session')
            self.assertEqual(event.text, '/model ' + choice)
            self.assertEqual(event.get_command_args(), choice)

    async def test_picker_flags_extra_tokens_and_other_routes_never_reach_native(self):
        for args in ('', '--global', 'deepseek --global', 'deepseek --session',
                     'deepseek --runtime on', 'deepseek --reasoning high',
                     'deepseek --refresh', 'deepseek --once', 'glm deepseek',
                     'custom:https://fixture.invalid', 'deepseek\n--global'):
            self.assertEqual(await self.native._handle_model_command_locked(self.event(args)), model_policy.HELP)
        self.assertEqual(self.calls, [])

    async def test_other_chats_and_users_cannot_switch(self):
        for changes in ({'user_id': '654321'}, {'chat_id': '654321'},
                        {'chat_type': 'group'}, {'is_bot': True}):
            source = SimpleNamespace(**{**vars(self.source), **changes})
            self.assertEqual(await self.native._handle_model_command_locked(
                self.event('deepseek', source)), model_policy.HELP)
        self.assertEqual(self.calls, [])

    async def test_missing_deepseek_key_preserves_current_model(self):
        with patch.dict(os.environ, {'DEEPSEEK_API_KEY': ''}):
            for choice in ('deepseek', 'deepseek-pro'):
                reply = await self.native._handle_model_command_locked(self.event(choice))
                self.assertIn('current model has been kept', reply)
        self.assertEqual(self.calls, [])

    async def test_commit_rejects_picker_and_global_or_extended_scope(self):
        safe = dict(persist_global=False, one_turn=False, reasoning_effort='')
        for changes in ({'persist_global': True}, {'one_turn': True}, {'reasoning_effort': 'high'}):
            result = await self.native._commit_model_switch_locked(
                'route', SimpleNamespace(**{**safe, **changes}), source=self.source, picker=False)
            self.assertEqual(result, model_policy.HELP)
        self.assertEqual(await self.native._commit_model_switch_locked(
            'route', SimpleNamespace(**safe), source=self.source, picker=True), model_policy.HELP)
        self.assertEqual(await self.native._commit_model_switch_locked(
            'route', SimpleNamespace(), source=self.source, picker=False), model_policy.HELP)
        self.assertEqual(self.calls, [])
        self.assertEqual(await self.native._commit_model_switch_locked(
            'route', SimpleNamespace(**safe), source=self.source, picker=False), model_policy.HELP)
        self.native.commit_during_handle = True
        self.assertEqual(await self.native._handle_model_command_locked(self.event('glm')), 'committed')
        # The per-task permission is removed even after a successful handler.
        self.assertEqual(await self.native._commit_model_switch_locked(
            'route', SimpleNamespace(**safe), source=self.source, picker=False), model_policy.HELP)

    async def test_non_telegram_keeps_native_behavior(self):
        source = SimpleNamespace(platform=SimpleNamespace(value='matrix'))
        self.assertEqual(await self.native._handle_model_command_locked(
            self.event('arbitrary --global', source)), 'handled')
        self.assertEqual(await self.native._commit_model_switch_locked(
            'route', SimpleNamespace(), source=source, picker=True), 'committed')

    def test_native_api_changes_fail_closed(self):
        class Changed:
            async def _handle_model_command_locked(self, event, new_required_argument):
                pass

            async def _commit_model_switch_locked(self, result, ctx, *, source, picker):
                pass

        with patch.dict(sys.modules, {
                'gateway.slash_commands_model': SimpleNamespace(GatewayModelCommandsMixin=Changed)}):
            with self.assertRaises(RuntimeError):
                model_policy.install(TelegramPolicy('123456'))


if __name__ == '__main__':
    unittest.main()
