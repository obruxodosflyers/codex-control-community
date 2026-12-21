import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).parents[1] / "src"
sys.path.insert(0, str(APP))
from codex_control import control_features as features
from codex_control import launcher
from codex_control import main


class SecurityTests(unittest.TestCase):
    def test_dpapi_round_trip(self):
        clear = b'{"tokens":{"account_id":"workspace-a"}}'
        sealed = features.protect(clear)
        if os.name == "nt":
            self.assertNotEqual(clear, sealed)
        else:
            self.assertEqual(clear, sealed)
        self.assertEqual(clear, features.unprotect(sealed))

    def test_session_validation_rejects_stale_urls(self):
        class Response:
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *_):
                return None

        with patch.object(launcher, "port", return_value=8766), \
             patch.object(launcher, "urlopen", return_value=Response()) as open_url:
            self.assertTrue(launcher.session_is_live("http://127.0.0.1:8766/#fresh"))
            open_url.assert_called_once()
        self.assertFalse(launcher.session_is_live("http://127.0.0.1:8767/#stale"))
        self.assertFalse(launcher.session_is_live("http://localhost:8766/#foreign"))
        self.assertFalse(launcher.session_is_live("http://127.0.0.1:8766/"))

    def test_profile_session_seals_plaintext(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            payload = b'{"tokens":{"account_id":"workspace-a"}}'
            (home / "auth.json").write_bytes(payload)
            with features.ProfileAuthSession(home):
                self.assertEqual(payload, (home / "auth.json").read_bytes())
            self.assertFalse((home / "auth.json").exists())
            self.assertEqual(payload, features.unprotect((home / "auth.dpapi").read_bytes()))

    def test_profile_session_keeps_vault_if_runtime_consumes_plaintext(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            payload = b'{"tokens":{"account_id":"workspace-a"}}'
            (home / "auth.json").write_bytes(payload)
            features.seal_profile(home)
            with features.ProfileAuthSession(home):
                (home / "auth.json").unlink()
            self.assertEqual(payload, features.unprotect((home / "auth.dpapi").read_bytes()))

    def test_switch_and_rollback_material(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            profile, shared = root / "profile", root / "shared"
            profile.mkdir(); shared.mkdir()
            old = b'{"tokens":{"account_id":"old"}}'
            new = b'{"tokens":{"account_id":"new"}}'
            (profile / "auth.json").write_bytes(new)
            features.seal_profile(profile)
            (shared / "auth.json").write_bytes(old)
            recovery = root / "recovery.dpapi"
            with patch.object(features, "shared_codex_home", return_value=shared), patch.object(features, "desktop_running", return_value=False):
                result = features.switch_profile(profile, recovery)
            self.assertFalse(result["desktop_restarted"])
            self.assertEqual(new, (shared / "auth.json").read_bytes())
            self.assertFalse(recovery.exists())

    def test_desktop_stop_escalates_after_grace_period(self):
        paths = [[(123, r"C:\Program Files\WindowsApps\OpenAI.Codex_x\app\ChatGPT.exe")],
                 [(123, r"C:\Program Files\WindowsApps\OpenAI.Codex_x\app\ChatGPT.exe")], []]
        with patch.object(features, "_process_paths", side_effect=paths), \
             patch.object(features.time, "monotonic", side_effect=[0, 0, 0, 0, 5, 5]), \
             patch.object(features.time, "sleep"), \
             patch.object(features.subprocess, "run") as run:
            features.stop_desktop()
        first = run.call_args_list[0].args[0]
        second = run.call_args_list[1].args[0]
        self.assertNotIn("/F", first)
        self.assertIn("/F", second)


class DataTests(unittest.TestCase):
    def test_recent_official_sample_stays_confirmed_during_transient_states(self):
        windows=[{"reset":1200}]
        self.assertTrue(main.sample_confirmed(950,"Aguardando consulta",windows,1000))
        self.assertTrue(main.sample_confirmed(950,"Última leitura preservada",windows,1000))
        self.assertFalse(main.sample_confirmed(950,"Erro",windows,1000))
        self.assertFalse(main.sample_confirmed(800,"Atualizada",windows,1000))

    def test_scope_is_detected_from_official_plan(self):
        self.assertEqual(main.scope_from_plan("plus"), "personal")
        self.assertEqual(main.scope_from_plan("team"), "workspace")
        self.assertEqual(main.scope_from_plan("business"), "workspace")
        self.assertEqual(main.scope_from_plan("Não informado"), "pending")

    def test_auto_target_respects_five_percent_reserve(self):
        now=1000
        self.assertTrue(main.auto_target_ready({"last":950,"effective":6},5,now))
        self.assertFalse(main.auto_target_ready({"last":950,"effective":5},5,now))
        self.assertFalse(main.auto_target_ready({"last":950,"effective":1},5,now))
        self.assertFalse(main.auto_target_ready({"last":800,"effective":80},5,now))

    def test_sort_uses_weekly_quota_below_reserve(self):
        accounts = [
            {"id":"contact","effective":4,"weekly":69,"confirmed":True},
            {"id":"bruxo","effective":0,"weekly":83,"confirmed":True},
        ]
        accounts.sort(key=lambda a:main.account_sort_key(a,"other",5),reverse=True)
        self.assertEqual([a["id"] for a in accounts],["bruxo","contact"])

    def test_sort_keeps_active_account_first(self):
        accounts = [
            {"id":"available","effective":90,"weekly":90,"confirmed":True},
            {"id":"active","effective":0,"weekly":10,"confirmed":True},
        ]
        accounts.sort(key=lambda a:main.account_sort_key(a,"active",5),reverse=True)
        self.assertEqual(accounts[0]["id"],"active")

    def test_quota_normalization_rejects_invented_values(self):
        result = main.normalize({"rateLimits":{"limitId":"codex","primary":{"usedPercent":35,"windowDurationMins":300,"resetsAt":123},"secondary":{"usedPercent":110,"windowDurationMins":10080}}})
        self.assertEqual(result[0]["windows"][0]["used"], 35)
        self.assertIsNone(result[0]["windows"][1]["used"])

    def test_thread_id_validation(self):
        self.assertTrue(main.re_full_thread("019abc_test-1"))
        self.assertFalse(main.re_full_thread("../../auth.json"))

    def test_continuation_uses_official_cli_without_bypass(self):
        with patch.object(main, "CLI", ["codex"]):
            command = main.continuation_command("019abc_test-1")
        self.assertEqual(command[:4], ["codex", "exec", "resume", "019abc_test-1"])
        self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", command)
        self.assertIn("Continue o trabalho", command[-1])

    def test_usage_sanitizer_keeps_only_aggregates(self):
        usage = main.sanitize_usage({"summary":{"lifetimeTokens":1234,"secret":"x"},"dailyTokenUsage":[{"startDate":"2026-12-20","tokens":50,"other":"x"}]})
        self.assertEqual(usage,{"lifetime_tokens":1234,"daily":[{"date":"2026-12-20","tokens":50}]})

    def test_impact_estimate_is_monotonic_and_handles_missing(self):
        self.assertIsNone(main.estimate_impact(None))
        estimate=main.estimate_impact(1000)
        self.assertEqual(len(estimate["energy_wh"]),3)
        self.assertEqual(estimate["energy_wh"],sorted(estimate["energy_wh"]))
        self.assertEqual(estimate["water_ml"],sorted(estimate["water_ml"]))
        million=main.estimate_impact(1_000_000)
        self.assertEqual(million["api_usd"],[1.75,4.2,14.0])
        self.assertEqual(million["api_model"],"gpt-5.3-codex")

    def test_local_usage_reads_only_account_and_latest_thread_total(self):
        from codex_control.local_usage import account_key, read_session
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"session.jsonl"
            rows=[
                {"type":"session_meta","payload":{"creator_account_id":"account-1","cwd":"ignored"}},
                {"type":"response_item","payload":{"content":"must never be inspected"}},
                {"type":"token_usage_record","payload":{"thread_token_usage":{"total_tokens":100}}},
                {"type":"token_usage_record","payload":{"thread_token_usage":{"total_tokens":250}}},
            ]
            path.write_text("\n".join(json.dumps(row) for row in rows),encoding="utf-8")
            self.assertEqual(read_session(path),{"account":account_key("account-1"),"tokens":250})


if __name__ == "__main__":
    unittest.main()
