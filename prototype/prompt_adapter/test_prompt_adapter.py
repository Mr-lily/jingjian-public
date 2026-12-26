import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from blind_pairs import pairs
from prompt_adapter import compile_prompt, locked_digest, SKILL


def fixture(code="C01"):
    return json.loads(
        (Path(__file__).with_name("fixtures") / (code + ".json")).read_text("utf8")
    )["request"]


def simulated():
    return dict(
        vendor="fixture",
        surface="offline",
        model_version="test-only",
        docs_url="https://example.invalid/mock",
        verified_at="2020-01-01T00:00:00Z",
        verified=True,
        types=["audio", "image", "video"],
        formats=dict(video=["mp4"], image=["jpg"], audio=["wav"]),
        limits=dict(
            max_inputs=4,
            max_duration_ms=15000,
            audio_modes=["silent", "source_sync", "soundtrack"],
        ),
    )


class Adapter(unittest.TestCase):
    def block(self, data, reason=None):
        result = compile_prompt(data)
        self.assertEqual(result["state"], "blocked")
        self.assertEqual(result["prompt_text"], "")
        self.assertEqual(result["reference_map"], [])
        if reason:
            self.assertIn(reason, result["fallback_reason"])

    def test_three_drafts_no_calls(self):
        with patch("socket.socket", side_effect=AssertionError) as net, patch(
            "subprocess.Popen", side_effect=AssertionError
        ) as proc:
            for case in ("C01", "C02", "C03"):
                data = fixture(case)
                original = deepcopy(data)
                out = compile_prompt(data)
                self.assertEqual(data, original)
                self.assertEqual(out["state"], "draft")
                self.assertEqual(out["skill_commit"], SKILL)
                self.assertTrue(out["warnings"])
                for s in data["scenes"]:
                    self.assertIn(
                        f"[{s['start_ms']},{s['end_ms']}) ms", out["prompt_text"]
                    )
                    self.assertIn(s["viewer_intent"], out["prompt_text"])
                self.assertEqual(
                    len(out["prompt_text"].split(") ms ")) - 1, len(data["scenes"])
                )
            net.assert_not_called()
            proc.assert_not_called()

    def test_profile_gate(self):
        data = fixture()
        data["capability_profile"] = simulated()
        self.assertEqual(compile_prompt(data)["state"], "ready")
        for change in (
            dict(verified=False),
            dict(types=["image"]),
            dict(formats={}),
            dict(limits={}),
            dict(verified_at="2099-12-01T00:00:00Z"),
            dict(docs_url=""),
            dict(limits=dict(simulated()["limits"], audio_modes=["silent"])),
            dict(limits=dict(simulated()["limits"], max_inputs=3)),
            dict(limits=dict(simulated()["limits"], max_duration_ms=14999)),
        ):
            data["capability_profile"] = dict(simulated(), **change)
            self.assertEqual(compile_prompt(data)["state"], "draft")

    def test_approval(self):
        for change in (
            dict(state="draft"),
            dict(reviewer="A"),
            dict(concept_revision=1),
            dict(asset_ver="other"),
            dict(brief_ver="bad"),
            dict(id=""),
        ):
            data = fixture()
            data["approval_ref"].update(change)
            self.block(data)
        for invalid in ({}, None, [], {"approval_ref": None}):
            self.block(invalid)

    def test_rights(self):
        for change in (
            dict(authorized=False),
            dict(authorized=1),
            dict(source="third_party_analysis"),
            dict(project_id="another"),
            dict(asset_ver="stale"),
            dict(version="v2"),
            dict(expires_at="2001-01-01T00:00:00Z"),
            dict(expires_at="2099-01-01"),
            dict(allowed_uses=["reference"]),
            dict(allowed_uses=["output"]),
            dict(duration_ms=2999),
        ):
            data = fixture()
            data["asset_manifest"][0].update(change)
            self.block(data)

    def test_bad_reference(self):
        for change in (
            dict(asset_id="V99"),
            dict(asset_id="A01"),
            dict(audio="V01"),
            dict(audio="create_music"),
            dict(scene_id="s03"),
            dict(constraint_ids=["extra"]),
            dict(viewer_intent="素材@视频4"),
            dict(concept_id="C02"),
        ):
            data = fixture()
            data["scenes"][0].update(change)
            self.block(data)
        data = fixture()
        data["asset_manifest"].append(data["asset_manifest"][0])
        self.block(data, "重复引用")

    def test_no_new_audio(self):
        for idx, change in (
            (1, dict(allowed_uses=["reference", "output"])),
            (3, dict(has_audio=False)),
            (3, dict(allowed_uses=["reference", "output"])),
        ):
            data = fixture()
            data["asset_manifest"][idx].update(change)
            self.block(data)
        data = fixture()
        data["scenes"][0]["audio"] = "source_sync"
        self.block(data, "原声")

    def test_bad_time(self):
        for i, start, end in (
            (0, -1, 3000),
            (0, 0, 0),
            (1, 3000, 2000),
            (1, 2999, 8000),
            (1, 3001, 8000),
            (2, 8000, 15001),
            (1, 3000.0, 8000),
            (2, 8000, 14999),
        ):
            data = fixture()
            data["scenes"][i].update(start_ms=start, end_ms=end)
            self.block(data)
        data = fixture()
        data["scenes"] = []
        self.block(data)

    def test_commands_and_facts(self):
        for change, reason in (
            (dict(camera_intent="push+pull"), "冲突"),
            (dict(transition="end"), "冲突"),
            (dict(allowed_text="门票免费"), "字幕"),
            (dict(event="free_entry"), "事实"),
            (dict(preserve_geometry=False), "几何"),
            (dict(constraint_ids=[]), "限制"),
        ):
            data = fixture()
            data["scenes"][0].update(change)
            self.block(data, reason)
        data = fixture()
        data["approved_fact_refs"]["listen"]["description"] = "全城唯一免费景区"
        self.block(data, "锁定创意")

    def test_no_spoilers(self):
        data = fixture()
        data["approval_ref"].update(
            approved_cover_text=["古村水车"], cover_text="古村水车"
        )
        self.block(data, "封面提前")
        data = fixture()
        data["approved_fact_refs"]["listen"]["captions"] = ["水车转了"]
        data["scenes"][0]["allowed_text"] = "水车转了"
        self.block(data, "提前揭晓")
        data = fixture()
        data["approval_ref"].update(
            approved_cover_text=["水 · 车"], cover_text="水 · 车"
        )
        self.block(data, "封面提前")
        data = fixture()
        data["approval_ref"]["reveal"]["at_ms"] = 7000
        self.block(data, "关键事件时间")
        out = compile_prompt(fixture())
        self.assertNotIn("水车", out["prompt_text"].split("[8000,")[0])
        self.assertIn("水车全貌", out["prompt_text"].split("[8000,")[1])

    def test_order_and_usage(self):
        data = fixture()
        data["asset_manifest"].reverse()
        data["approval_ref"]["snapshot_sha256"] = locked_digest(data)
        result = compile_prompt(data)
        self.assertEqual(
            [r["token"] for r in result["reference_map"]],
            ["@视频1", "@视频2", "@音频1", "@视频3"],
        )
        self.assertIn("s01 ｜ @视频3", result["prompt_text"])
        self.assertEqual(result["reference_map"][2]["scene_ids"], ["s01"])
        self.assertIn("@图片1", compile_prompt(fixture("C02"))["prompt_text"])

    def test_digest(self):
        data = fixture()
        out = compile_prompt(data)
        self.assertEqual(compile_prompt(dict(reversed(list(data.items())))), out)
        data["capability_profile"] = simulated()
        self.assertNotEqual(out["input_digest"], compile_prompt(data)["input_digest"])
        data["scenes"][0]["viewer_intent"] = "改成宣传优惠"
        self.block(data, "锁定创意")
        self.assertNotEqual(out["input_digest"], compile_prompt(data)["input_digest"])

    def test_blind_material(self):
        paper, key = pairs(4312)
        self.assertEqual(len(paper), 3)
        for case in paper:
            self.assertEqual(set(case["options"]), {"甲", "乙"})
            self.assertEqual(
                case["options"][key[case["case"]]],
                compile_prompt(fixture(case["case"]))["prompt_text"],
            )
