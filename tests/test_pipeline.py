"""1.4.0 流水线离线测试：配方 CRUD、预检、质检规则、命名规则、扇出任务状态。

全部上游（ffprobe、画面清理、识别、翻译、配音）用假对象代替，不联网、不调用 ffmpeg。
"""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from yanyi_app import paths

_sandbox = tempfile.TemporaryDirectory()
with patch.object(paths, "app_dir", return_value=Path(_sandbox.name)):
    from yanyi_app import batch_pipeline as bp
    from yanyi_app import jobs
    from yanyi_app.local_dub import translate


def setUpModule():
    # 与 test_regressions 同进程运行时，DATA_DIR 可能指向它已清理的临时目录
    bp.DATA_DIR.mkdir(parents=True, exist_ok=True)


def tearDownModule():
    _sandbox.cleanup()


def _recipe(**over):
    data = {
        "name": "东南亚四站",
        "languages": [{"code": "id"}, {"code": "vi", "site": "越南Shopee"}],
        "glossary": [{"zh": "保温杯", "id": "termos", "vi": "bình giữ nhiệt"}],
        "budget_rmb": 50,
        "naming": "{商品}_{站点}_{语言}",
    }
    data.update(over)
    return data


def _video(name="商品A.mp4", content=b"x"):
    path = Path(_sandbox.name) / "inputs" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _probe(duration=30.0, **extra):
    info = {"duration": duration, "format": "mov,mp4", "video_codec": "h264", "audio_codec": "aac", "has_video": True, "has_audio": True}
    info.update(extra)
    return lambda _path: dict(info)


class RecipeTests(unittest.TestCase):
    def setUp(self):
        bp.RECIPES_PATH.unlink(missing_ok=True)

    def test_crud_roundtrip(self):
        created = bp.save_recipe(_recipe())
        self.assertEqual([l["code"] for l in created["languages"]], ["id", "vi"])
        self.assertEqual(created["languages"][0]["site"], "印尼站")
        self.assertEqual(created["languages"][1]["site"], "越南Shopee")
        self.assertEqual(created["bgm"], "drop")
        self.assertTrue(bp.RECIPES_PATH.is_file())
        stored = json.loads(bp.RECIPES_PATH.read_text(encoding="utf-8"))
        self.assertEqual(stored[0]["id"], created["id"])
        updated = bp.save_recipe({"budget_rmb": 80, "languages": ["th"]}, created["id"])
        self.assertEqual(updated["budget_rmb"], 80)
        self.assertEqual(updated["name"], "东南亚四站")
        self.assertEqual(updated["created_at"], created["created_at"])
        self.assertEqual(len(bp.list_recipes()), 1)
        self.assertTrue(bp.delete_recipe(created["id"]))
        self.assertFalse(bp.delete_recipe(created["id"]))
        self.assertEqual(bp.list_recipes(), [])

    def test_validation(self):
        with self.assertRaises(bp.SDKError):
            bp.save_recipe(_recipe(languages=["en", "fr"]))
        with self.assertRaises(bp.SDKError):
            bp.save_recipe(_recipe(budget_rmb=0))
        with self.assertRaises(bp.SDKError):
            bp.save_recipe(_recipe(naming="{商品}_{平台}"))
        with self.assertRaises(bp.SDKError):
            bp.save_recipe(_recipe(bgm="keep"))  # 【待补】：现有合成不支持保留背景音乐
        bp.save_recipe(_recipe())
        with self.assertRaises(bp.SDKError):
            bp.save_recipe(_recipe())  # 重名
        with self.assertRaises(bp.SDKError):
            bp.save_recipe({"name": "x"}, "missing-id")

    def test_duplicate_languages_and_glossary_cleanup(self):
        recipe = bp.normalize_recipe(_recipe(languages=["id", "id", "ms"], glossary=[{"zh": " ", "id": "a"}, {"zh": "杯", "ms": "cawan"}]))
        self.assertEqual([l["code"] for l in recipe["languages"]], ["id", "ms"])
        self.assertEqual(recipe["glossary"], [{"zh": "杯", "ms": "cawan"}])
        self.assertEqual(bp.glossary_pairs(recipe, "ms"), [("杯", "cawan")])
        self.assertEqual(bp.glossary_pairs(recipe, "id"), [])

    def test_corrupt_store_is_backed_up(self):
        bp.RECIPES_PATH.write_text("{not json", encoding="utf-8")
        self.assertEqual(bp.list_recipes(), [])
        self.assertTrue(list(bp.RECIPES_PATH.parent.glob("pipeline_recipes.json.corrupt.*.bak")))


class NamingTests(unittest.TestCase):
    def test_default_rule(self):
        name = bp.render_export_name(bp.DEFAULT_NAMING, {"商品": "保温杯", "站点": "印尼站", "语言": "id"})
        self.assertEqual(name, "保温杯_印尼站_id")

    def test_illegal_characters_and_missing_fields(self):
        name = bp.render_export_name("{商品}_{站点}_{语言}", {"商品": 'a/b:c*?"', "站点": "", "语言": "vi"})
        self.assertNotRegex(name, r'[\\/:*?"<>|]')
        self.assertTrue(name.startswith("a_b_c"))
        self.assertTrue(name.endswith("vi"))

    def test_other_fields(self):
        name = bp.render_export_name("{序号}-{商品}-{语言名}-{日期}", {"序号": "03", "商品": "杯", "语言名": "泰语", "日期": "20261213"})
        self.assertEqual(name, "03-杯-泰语-20261213")

    def test_validate(self):
        self.assertEqual(bp.validate_naming(""), bp.DEFAULT_NAMING)
        with self.assertRaises(bp.SDKError):
            bp.validate_naming("{站点}_{语言}")  # 会重名
        with self.assertRaises(bp.SDKError):
            bp.validate_naming("{商品}{颜色}")


class PrecheckTests(unittest.TestCase):
    def setUp(self):
        self.recipe = bp.normalize_recipe(_recipe())
        self.video = _video()

    def check(self, sources, **kw):
        kw.setdefault("probe", _probe())
        kw.setdefault("config", {})
        kw.setdefault("balance", 0.0)
        kw.setdefault("client_mode", False)
        return bp.precheck(sources, self.recipe, **kw)

    def test_ok_and_estimate(self):
        result = self.check([{"path": str(self.video)}])
        self.assertTrue(result["ok"], result)
        item = result["items"][0]
        self.assertEqual(item["duration"], 30.0)
        self.assertIn("h264", item["format"])
        self.assertEqual(set(item["est"]["per_lang_rmb"]), {"id", "vi"})
        self.assertGreater(item["est"]["wipe_rmb"], 0)
        self.assertAlmostEqual(result["total_rmb"], item["est"]["total_rmb"], places=4)

    def test_estimate_uses_billing_rates(self):
        cheap = self.check([{"path": str(self.video)}], config={"billing_rates": {"wipe_rmb_per_minute": 0}})
        self.assertEqual(cheap["items"][0]["est"]["wipe_rmb"], 0)

    def test_long_video_blocked_with_options(self):
        result = self.check([{"path": str(self.video)}], probe=_probe(900))
        self.assertFalse(result["ok"])
        item = result["items"][0]
        self.assertIn("600", item["blocked"])
        self.assertEqual(item["options"], ["split", "skip_wipe", "remove"])
        split = self.check([{"path": str(self.video), "decision": "split"}], probe=_probe(900))
        self.assertTrue(split["ok"], split)
        self.assertEqual(split["items"][0]["parts"], 2)
        skip = self.check([{"path": str(self.video), "decision": "skip_wipe"}], probe=_probe(900))
        self.assertTrue(skip["ok"], skip)
        self.assertEqual(skip["items"][0]["est"]["wipe_rmb"], 0)

    def test_long_video_ok_when_recipe_has_no_wipe(self):
        self.recipe = bp.normalize_recipe(_recipe(wipe={"enabled": False}))
        self.assertTrue(self.check([{"path": str(self.video)}], probe=_probe(900))["ok"])

    def test_bad_inputs(self):
        bad = _video("notes.txt")
        result = self.check([
            {"path": str(Path(_sandbox.name) / "missing.mp4")},
            {"path": str(bad)},
            {"path": str(self.video)},
        ], probe=_probe(20, has_audio=False))
        self.assertFalse(result["ok"])
        self.assertEqual(result["items"][0]["blocked"], "文件不存在")
        self.assertIn("不支持的格式", result["items"][1]["blocked"])
        self.assertIn("没有音轨", result["items"][2]["blocked"])
        removed = self.check([{"path": str(bad), "decision": "remove"}, {"path": str(self.video)}])
        self.assertTrue(removed["ok"])

    def test_budget_and_balance_block_whole_batch(self):
        tight = bp.normalize_recipe(_recipe(budget_rmb=0.01))
        result = bp.precheck([{"path": str(self.video)}], tight, probe=_probe(300), config={}, balance=0, client_mode=False)
        self.assertFalse(result["ok"])
        self.assertIn("超出单批预算", result["batch_blocks"][0])
        broke = self.check([{"path": str(self.video)}], balance=0.0, client_mode=True)
        self.assertFalse(broke["ok"])
        self.assertTrue(any("余额" in b for b in broke["batch_blocks"]))
        operator_mode = self.check([{"path": str(self.video)}], balance=0.0, client_mode=False)
        self.assertTrue(operator_mode["ok"])

    def test_too_many_items(self):
        with self.assertRaises(bp.SDKError):
            self.check([{"path": str(self.video)}] * (bp.MAX_ITEMS + 1))


class QcTests(unittest.TestCase):
    def rules(self, result):
        return [(f["index"], f["rule"]) for f in result["flags"]]

    def test_clean_pass(self):
        result = bp.run_qc(zh_texts=["你好"], tgt_texts=["xin chào"], rates=[1.1], confidences=None)
        self.assertTrue(result["passed"])
        self.assertTrue(any("置信度" in n for n in result["notes"]))

    def test_speedup_combines_tts_align_and_render(self):
        result = bp.run_qc(zh_texts=["一", "二"], tgt_texts=["a", "b"], rates=[1.0, 1.2], global_atempo=1.1)
        self.assertEqual(self.rules(result), [(2, "speedup")])  # 1.2 × 1.1 = 1.32 > 1.3
        render = bp.run_qc(zh_texts=["一"], tgt_texts=["a"], rates=[1.0], audio_tempo=1.31)
        self.assertEqual(self.rules(render), [(1, "speedup")])
        at_limit = bp.run_qc(zh_texts=["一"], tgt_texts=["a"], rates=[1.3])
        self.assertTrue(at_limit["passed"])

    def test_video_stretch(self):
        result = bp.run_qc(zh_texts=["一"], tgt_texts=["a"], rates=[1.0], video_setpts=1.25)
        self.assertEqual(self.rules(result), [(None, "stretch")])
        self.assertTrue(bp.run_qc(zh_texts=["一"], tgt_texts=["a"], rates=[1.0], video_setpts=1.2)["passed"])

    def test_cjk_residual_empty_and_glossary(self):
        result = bp.run_qc(
            zh_texts=["这个保温杯很好", "", "保温杯"],
            tgt_texts=["Cái bình giữ nhiệt 很好", "x", "cái cốc"],
            rates=[1, 1, 1],
            glossary=[("保温杯", "Bình giữ nhiệt")],
        )
        self.assertEqual(self.rules(result), [(1, "cjk"), (2, "empty"), (3, "glossary")])
        self.assertEqual(result["flagged_sentences"], [1, 2, 3])
        self.assertEqual(result["first_index"], 1)

    def test_low_confidence_when_available(self):
        result = bp.run_qc(zh_texts=["一", "二"], tgt_texts=["a", "b"], rates=[1, 1], confidences=[0.9, 0.4])
        self.assertEqual(self.rules(result), [(2, "asr_conf")])
        skipped = bp.run_qc(zh_texts=["一"], tgt_texts=["a"], rates=[1], confidences=[None])
        self.assertTrue(skipped["passed"])

    def test_thresholds_live_in_one_dict(self):
        self.assertEqual(set(bp.QC_THRESHOLDS) >= {"max_speedup", "max_video_stretch", "min_asr_confidence"}, True)
        relaxed = bp.run_qc(zh_texts=["一"], tgt_texts=["a"], rates=[1.5], thresholds={"max_speedup": 2.0})
        self.assertTrue(relaxed["passed"])

    def test_qc_for_job_reads_work_dir(self):
        from yanyi_app.local_dub.editor import paths_for
        from yanyi_app.local_dub.pipeline import qc_align_path, qc_rates_path, qc_render_meta_path
        from yanyi_app.local_dub.srt_utils import Cue, save_srt

        video = _video("qc_source.mp4")
        p = paths_for(video, bp.DATA_DIR / "local_dub", "id")
        save_srt(p.zh_srt, [Cue(1, 0, 1, "保温杯"), Cue(2, 1, 2, "好")])
        save_srt(p.tgt_srt, [Cue(1, 0, 1, "termos"), Cue(2, 1, 2, "bagus")])
        qc_rates_path(p).write_text(json.dumps({"rates": [1.0, 1.25]}), encoding="utf-8")
        qc_align_path(p).write_text(json.dumps({"global_atempo": 1.1}), encoding="utf-8")
        qc_render_meta_path(p).write_text(json.dumps({"audio_tempo": 1.0, "video_setpts": 1.05}), encoding="utf-8")
        result = bp.qc_for_job(str(video), "id", [("保温杯", "termos")])
        self.assertEqual([(f["index"], f["rule"]) for f in result["flags"]], [(2, "speedup")])


class GlossaryPromptTests(unittest.TestCase):
    def test_prompt_lists_only_terms_in_batch(self):
        text = translate.glossary_prompt([("保温杯", "termos"), ("杯盖", "tutup")], ["这个保温杯"])
        self.assertIn("保温杯 → termos", text)
        self.assertNotIn("杯盖", text)
        self.assertEqual(translate.glossary_prompt(None, ["x"]), "")

    def test_glossary_reaches_deepseek_prompt(self):
        reply = Mock()
        reply.choices = [Mock(message=Mock(content="1. termos bagus"), finish_reason="stop")]
        reply.usage = Mock(prompt_tokens=10, completion_tokens=5)
        client = Mock()
        client.chat.completions.create.return_value = reply
        with patch.object(translate, "_client", return_value=client):
            out = translate.translate_texts(["保温杯很好"], target_language="Indonesian", lang_code="id", api_key="test", glossary=[("保温杯", "termos")])
        self.assertEqual(out, ["termos bagus"])
        user_msg = client.chat.completions.create.call_args.kwargs["messages"][1]["content"]
        self.assertIn("术语表（强制）", user_msg)
        self.assertIn("保温杯 → termos", user_msg)


class FakeJobs:
    """JobManager 的最小替身：记录入队，状态由测试手动推进。"""

    def __init__(self):
        self.jobs = {}
        self.calls = []
        self.n = 0

    def add_listener(self, fn):
        pass

    def enqueue_translate(self, items):
        ids = []
        for payload, _ in items:
            self.n += 1
            jid = f"j{self.n}"
            self.jobs[jid] = {"id": jid, "phase": "queued", "mode": payload["mode"], "_payload": dict(payload), "files": [], "cost": {}, "error": ""}
            ids.append(jid)
        return {"job_ids": ids}

    def get(self, jid):
        job = self.jobs.get(jid)
        return dict(job) if job else None

    def set(self, jid, **fields):
        self.jobs[jid].update(fields)

    def retry_job(self, jid):
        self.calls.append(("retry", jid))
        self.jobs[jid]["phase"] = "queued"

    def resume_job(self, jid):
        self.calls.append(("resume", jid))
        self.jobs[jid]["phase"] = "queued"

    def release_held(self, jid):
        self.calls.append(("release", jid))
        self.jobs[jid]["phase"] = "queued"
        self.jobs[jid].pop("_held", None)

    def hold_queued(self, ids, message):
        n = 0
        for jid in ids:
            if self.jobs.get(jid, {}).get("phase") == "queued":
                self.jobs[jid].update(phase="paused", _held=True)
                n += 1
        self.calls.append(("hold", sorted(ids)))
        return n

    def requeue_pipeline_job(self, jid, updates, message):
        self.calls.append(("requeue", jid, dict(updates)))
        self.jobs[jid]["_payload"].update(updates)
        self.jobs[jid]["phase"] = "queued"

    def mark_for_review(self, jid, message):
        self.calls.append(("review", jid))
        self.jobs[jid]["phase"] = "awaiting_edit"

    def close_review(self, jid, message):
        self.calls.append(("close", jid))
        self.jobs[jid]["phase"] = "succeed"

    def cancel_job(self, jid):
        self.jobs[jid]["phase"] = "cancelled"


class FanOutTests(unittest.TestCase):
    def setUp(self):
        bp.BATCHES_PATH.unlink(missing_ok=True)
        self.jobs = FakeJobs()
        self.qc_result = {"passed": True, "flags": [], "notes": []}
        self.pm = bp.PipelineManager(self.jobs, autostart=False, qc=lambda *a, **k: dict(self.qc_result))
        self.pm._restored = False
        self.recipe = bp.normalize_recipe(_recipe(languages=["id", "ms", "vi"]))
        self.video = _video("fan.mp4")
        cfg = patch.object(bp, "load_config", return_value={"download_dir": str(Path(_sandbox.name) / "dl")})
        cfg.start()
        self.addCleanup(cfg.stop)
        op = patch("yanyi_app.operator.client_mode", return_value=False)
        op.start()
        self.addCleanup(op.stop)

    def make(self, recipe=None, duration=30.0):
        return self.pm.create_batch(recipe or self.recipe, [{"path": str(self.video), "product": "保温杯"}], name=self.id().rsplit(".", 1)[-1],
                                    config={"download_dir": str(Path(_sandbox.name) / "dl")},
                                    probe=_probe(duration), balance=0, client_mode=False)

    def finish_dub(self, jid, name):
        out = Path(_sandbox.name) / "staging" / f"{name}.mp4"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"video")
        self.jobs.set(jid, phase="succeed", files=[str(out)], cost={"total_rmb": 0.2, "total_text": "¥0.20"})

    def batch(self, bid):
        return self.pm.get(bid)

    def test_wipe_once_asr_once_then_fan_out_per_language(self):
        bid = self.make()["id"]
        self.pm.reconcile()
        item = self.batch(bid)["items"][0]
        self.assertEqual(item["status"], "wiping")
        wipe_job = self.jobs.jobs[item["wipe_job_id"]]
        self.assertEqual(wipe_job["mode"], "wipe")
        self.assertTrue(wipe_job["_payload"]["erase_original_subtitle"])
        self.assertEqual(wipe_job["_payload"]["_pipeline"]["stage"], "wipe")
        # 清理完成 → 只开一条识别任务（首语言，停在 asr）
        clean = Path(_sandbox.name) / "clean.mp4"
        clean.write_bytes(b"c")
        self.jobs.set(item["wipe_job_id"], phase="succeed", files=[str(clean)], cost={"wipe_rmb": 0.08})
        self.pm.reconcile()
        item = self.batch(bid)["items"][0]
        self.assertEqual(item["status"], "asr")
        asr = self.jobs.jobs[item["asr_job_id"]]
        self.assertEqual(asr["_payload"]["stop_after"], "asr")
        self.assertEqual(asr["_payload"]["file_path"], str(clean))
        self.assertEqual(asr["_payload"]["target_lang"], "id")
        self.assertEqual(asr["_payload"]["glossary"], [["保温杯", "termos"]])
        self.assertEqual(len(self.jobs.jobs), 2)
        self.assertAlmostEqual(self.batch(bid)["spent_rmb"], 0.08)
        # 识别完成（awaiting_edit）→ 首语言继续，其余语言各一条
        self.jobs.set(item["asr_job_id"], phase="awaiting_edit", editor_stage="asr")
        self.pm.reconcile()
        item = self.batch(bid)["items"][0]
        self.assertEqual(item["status"], "dubbing")
        self.assertIn(("requeue", item["asr_job_id"], {"dub_mode": "auto", "stop_after": "", "continue_dub": True, "skip_translate": False}), self.jobs.calls)
        dub_ids = [v["job_id"] for v in item["variants"]]
        self.assertEqual(dub_ids[0], item["asr_job_id"])
        self.assertEqual(len(set(dub_ids)), 3)
        langs = [self.jobs.jobs[j]["_payload"]["target_lang"] for j in dub_ids]
        self.assertEqual(langs, ["id", "ms", "vi"])
        for jid in dub_ids[1:]:
            payload = self.jobs.jobs[jid]["_payload"]
            self.assertEqual(payload["file_path"], str(clean))  # 复用同一份清理结果和识别
            self.assertEqual(payload["mode"], "local_dub")
            self.assertNotIn("stop_after", [k for k, v in payload.items() if v == "asr"])
        self.assertEqual(sum(1 for j in self.jobs.jobs.values() if j["mode"] == "wipe"), 1)
        # 全部完成：一条合格、一条进复核、一条失败
        self.finish_dub(dub_ids[0], "a")
        self.pm.reconcile()
        self.qc_result = {"passed": False, "flags": [{"index": 2, "rule": "cjk"}], "flagged_sentences": [2], "first_index": 2, "notes": []}
        self.finish_dub(dub_ids[1], "b")
        self.pm.reconcile()
        self.jobs.set(dub_ids[2], phase="failed", error="第 3 句配音失败：疑似吞字")
        self.pm.reconcile()
        batch = self.batch(bid)
        statuses = [v["status"] for v in batch["items"][0]["variants"]]
        self.assertEqual(statuses, ["passed", "review", "failed"])
        self.assertEqual(batch["status"], "review")
        self.assertTrue(batch["notify_pending"])
        self.assertIn(("review", dub_ids[1]), self.jobs.calls)
        exported = batch["items"][0]["variants"][0]["outputs"]
        self.assertEqual(len(exported), 1)
        self.assertTrue(exported[0].endswith(str(Path("印尼站") / "保温杯_印尼站_id.mp4")), exported)
        self.assertTrue(Path(exported[0]).is_file())
        summary = bp.summarize(batch)
        self.assertEqual((summary["passed"], summary["review"], summary["failed"], summary["total"]), (1, 1, 1, 3))
        self.assertAlmostEqual(summary["spent_rmb"], 0.48)
        # 复核队列 + 人工确认通过
        review = self.pm.review_queue()
        self.assertEqual([r["job_id"] for r in review], [dub_ids[1]])
        self.pm.approve(bid, batch["items"][0]["id"], "ms")
        batch = self.batch(bid)
        self.assertEqual(batch["items"][0]["variants"][1]["status"], "passed")
        self.assertAlmostEqual(batch["spent_rmb"], 0.48)  # 确认通过不再计费
        self.assertEqual(batch["status"], "done")
        # 持久化：重启后读回
        again = bp.PipelineManager(self.jobs, autostart=False)
        self.assertEqual(again.get(bid)["status"], "done")

    def test_skip_wipe_goes_straight_to_asr(self):
        recipe = bp.normalize_recipe(_recipe(wipe={"enabled": False}))
        bid = self.make(recipe)["id"]
        self.pm.reconcile()
        item = self.batch(bid)["items"][0]
        self.assertEqual(item["status"], "asr")
        self.assertFalse(item["wipe_job_id"])
        self.assertEqual(self.jobs.jobs[item["asr_job_id"]]["_payload"]["file_path"], str(self.video))

    def test_retryable_errors_get_two_auto_retries(self):
        bid = self.make(bp.normalize_recipe(_recipe(wipe={"enabled": False}, languages=["id"])))["id"]
        self.pm.reconcile()
        jid = self.batch(bid)["items"][0]["asr_job_id"]
        for attempt in range(3):
            self.jobs.set(jid, phase="failed", error="处理失败：Read timed out")
            self.pm.reconcile()
        retries = [c for c in self.jobs.calls if c[0] == "retry"]
        self.assertEqual(len(retries), 2)
        item = self.batch(bid)["items"][0]
        self.assertEqual(item["status"], "failed")
        self.assertEqual(item["variants"][0]["status"], "failed")
        self.assertEqual(self.batch(bid)["status"], "failed")

    def test_non_retryable_failure_does_not_stop_other_items(self):
        other = _video("other.mp4")
        recipe = bp.normalize_recipe(_recipe(wipe={"enabled": False}, languages=["id"]))
        bid = self.pm.create_batch(recipe, [{"path": str(self.video)}, {"path": str(other)}], config={}, probe=_probe(), balance=0, client_mode=False)["id"]
        self.pm.reconcile()
        a, b = self.batch(bid)["items"]
        self.jobs.set(a["asr_job_id"], phase="failed", error="没有识别到任何语音")
        self.pm.reconcile()
        self.assertEqual([c for c in self.jobs.calls if c[0] == "retry"], [])
        self.assertEqual(self.jobs.jobs[b["asr_job_id"]]["phase"], "queued")
        self.assertEqual(self.batch(bid)["status"], "running")

    def test_budget_hit_pauses_batch_until_resume(self):
        recipe = bp.normalize_recipe(_recipe(wipe={"enabled": False}, languages=["id", "vi"], budget_rmb=1))
        bid = self.make(recipe)["id"]
        self.pm.reconcile()
        batch = self.batch(bid)
        batch["spent_rmb"] = 0.999  # 实际花费超出预估
        jid = batch["items"][0]["asr_job_id"]
        self.jobs.set(jid, phase="awaiting_edit")
        self.pm.reconcile()
        batch = self.batch(bid)
        self.assertEqual(batch["status"], "paused")
        self.assertIn("预算", batch["pause_reason"])
        self.assertFalse(batch["items"][0]["variants"][1]["job_id"])
        resumed = self.pm.resume(bid, budget_rmb=20)
        self.assertEqual(resumed["status"], "running")
        self.pm.reconcile()
        self.assertTrue(self.batch(bid)["items"][0]["variants"][1]["job_id"])

    def test_credit_error_pauses_instead_of_failing(self):
        bid = self.make(bp.normalize_recipe(_recipe(wipe={"enabled": False}, languages=["id"])))["id"]
        self.pm.reconcile()
        jid = self.batch(bid)["items"][0]["asr_job_id"]
        self.jobs.set(jid, phase="failed", error="余额不足，请联系服务商充值后再配音")
        self.pm.reconcile()
        batch = self.batch(bid)
        self.assertEqual(batch["status"], "paused")
        self.assertEqual(batch["items"][0]["status"], "asr")
        self.pm.resume(bid)
        self.assertIn(("retry", jid), self.jobs.calls)

    def test_enqueue_credit_error_pauses_batch(self):
        bid = self.make()["id"]
        self.jobs.enqueue_translate = Mock(side_effect=bp.SDKError("余额不足，请联系服务商充值后再配音"))
        self.pm.reconcile()
        batch = self.batch(bid)
        self.assertEqual(batch["status"], "paused")
        self.assertIn("余额不足", batch["pause_reason"])
        self.assertEqual(batch["items"][0]["status"], "pending")

    def test_restart_resumes_paused_dub_jobs(self):
        bid = self.make(bp.normalize_recipe(_recipe(wipe={"enabled": False}, languages=["id"])))["id"]
        self.pm.reconcile()
        jid = self.batch(bid)["items"][0]["asr_job_id"]
        self.jobs.set(jid, phase="paused")  # JobManager._restore 把未完成配音置为暂停
        restarted = bp.PipelineManager(self.jobs, autostart=False, qc=lambda *a, **k: {"passed": True, "flags": []})
        restarted.reconcile()
        self.assertIn(("resume", jid), self.jobs.calls)

    def test_restart_interrupted_wipe_pauses_batch_no_auto_rerun(self):
        bid = self.make()["id"]
        self.pm.reconcile()
        wid = self.batch(bid)["items"][0]["wipe_job_id"]
        self.jobs.set(wid, phase="failed", error="软件重启后任务已停止，避免画面清理重复扣费。可手动重试")
        self.pm.reconcile()
        self.assertEqual(self.batch(bid)["status"], "paused")
        self.assertNotIn(("retry", wid), self.jobs.calls)
        self.pm.resume(bid)
        self.assertIn(("retry", wid), self.jobs.calls)

    def test_review_redub_reruns_qc(self):
        bid = self.make(bp.normalize_recipe(_recipe(wipe={"enabled": False}, languages=["id"])))["id"]
        self.pm.reconcile()
        jid = self.batch(bid)["items"][0]["asr_job_id"]
        self.jobs.set(jid, phase="awaiting_edit")
        self.pm.reconcile()
        self.qc_result = {"passed": False, "flags": [{"index": 1, "rule": "empty"}], "flagged_sentences": [1], "notes": []}
        self.finish_dub(jid, "r1")
        self.pm.reconcile()
        self.assertEqual(self.batch(bid)["items"][0]["variants"][0]["status"], "review")
        # 用户在字幕校对里改完点「开始配音」→ 任务重新排队
        self.jobs.set(jid, phase="queued")
        self.pm.reconcile()
        self.assertEqual(self.batch(bid)["items"][0]["variants"][0]["status"], "processing")
        self.assertEqual(self.batch(bid)["status"], "running")
        self.qc_result = {"passed": True, "flags": [], "notes": []}
        self.finish_dub(jid, "r2")
        self.pm.reconcile()
        batch = self.batch(bid)
        self.assertEqual(batch["items"][0]["variants"][0]["status"], "passed")
        self.assertEqual(batch["status"], "done")
        self.assertAlmostEqual(batch["spent_rmb"], 0.4)  # 重配按现有规则再计一次

    def test_split_creates_parts(self):
        parts = [_video("long_p00.mp4"), _video("long_p01.mp4")]
        batch = self.pm.create_batch(self.recipe, [{"path": str(self.video), "product": "长视频", "decision": "split"}],
                                     config={}, probe=_probe(900), splitter=lambda p, d: parts, balance=0, client_mode=False)
        self.assertEqual([i["product"] for i in batch["items"]], ["长视频_p01", "长视频_p02"])
        self.assertTrue(all(i["wipe"] for i in batch["items"]))

    def test_create_refuses_failed_precheck(self):
        with self.assertRaises(bp.SDKError):
            self.make(duration=900)

    def test_cancel_marks_everything_failed(self):
        bid = self.make()["id"]
        self.pm.reconcile()
        batch = self.pm.cancel(bid)
        self.assertTrue(all(v["status"] == "failed" for v in batch["items"][0]["variants"]))
        self.assertEqual(batch["status"], "failed")


class JobManagerPipelineTests(unittest.TestCase):
    def setUp(self):
        m = jobs.JobManager.__new__(jobs.JobManager)
        m._lock = threading.RLock()
        m.jobs, m.queue, m.active, m._cancel = {}, [], set(), {}
        m._last_progress_save = 0.0
        m._listeners = []
        m._persist_unlocked = Mock()
        m._dispatch = Mock()
        self.m = m

    def test_language_variants_are_not_deduplicated(self):
        video = _video("dedupe.mp4")
        base = {"mode": "local_dub", "file_path": str(video), "task_name": "杯"}
        keys = [self.m._fingerprints({**base, "_pipeline": {"batch_id": "b", "item_id": "i", "lang": lang, "stage": "dub"}}) for lang in ("id", "vi")]
        self.assertNotEqual(keys[0], keys[1])
        with patch("yanyi_app.operator.require_credits"):
            result = self.m.enqueue_translate([({**base, "_pipeline": {"batch_id": "b", "item_id": "i", "lang": l, "stage": "dub"}}, None) for l in ("id", "ms", "vi")])
        self.assertEqual(result["enqueued"], 3)

    def test_pipeline_failure_does_not_pause_other_jobs(self):
        self.m.jobs = {
            "p1": {"id": "p1", "mode": "local_dub", "phase": "dubbing", "_payload": {"_pipeline": {"batch_id": "b"}}, "logs": []},
            "p2": {"id": "p2", "mode": "local_dub", "phase": "queued", "_payload": {"_pipeline": {"batch_id": "b"}}, "logs": []},
            "n1": {"id": "n1", "mode": "local_dub", "phase": "queued", "_payload": {}, "logs": []},
        }
        self.m.queue = ["p2", "n1"]
        self.m._fail("p1", jobs.SDKError("疑似吞字"))
        self.assertEqual(self.m.jobs["p2"]["phase"], "queued")
        self.assertEqual(self.m.jobs["n1"]["phase"], "queued")
        # 普通任务失败仍按旧规则暂停排队的普通配音，但不动流水线任务
        self.m.jobs["n0"] = {"id": "n0", "mode": "local_dub", "phase": "dubbing", "_payload": {}, "logs": []}
        self.m._fail("n0", jobs.SDKError("疑似吞字"))
        self.assertEqual(self.m.jobs["n1"]["phase"], "paused")
        self.assertEqual(self.m.jobs["p2"]["phase"], "queued")

    def test_hold_release_requeue_review(self):
        self.m.jobs = {"a": {"id": "a", "mode": "local_dub", "phase": "queued", "_payload": {}, "logs": []}}
        self.m.queue = ["a"]
        self.assertEqual(self.m.hold_queued({"a"}, "预算"), 1)
        self.assertEqual(self.m.queue, [])
        self.assertEqual(self.m.jobs["a"]["phase"], "paused")
        self.assertTrue(self.m.release_held("a"))
        self.assertEqual(self.m.queue, ["a"])
        self.m.queue = []
        self.m.jobs["a"]["phase"] = "awaiting_edit"
        self.m.requeue_pipeline_job("a", {"dub_mode": "auto", "stop_after": ""}, "继续")
        self.assertEqual(self.m.jobs["a"]["_payload"]["dub_mode"], "auto")
        self.assertEqual(self.m.queue, ["a"])
        self.m.queue = []
        self.m.jobs["a"]["phase"] = "succeed"
        self.m.mark_for_review("a", "需复核")
        self.assertEqual((self.m.jobs["a"]["phase"], self.m.jobs["a"]["editor_stage"]), ("awaiting_edit", "translate"))
        self.m.close_review("a", "ok")
        self.assertEqual(self.m.jobs["a"]["phase"], "succeed")

    def test_listener_called_when_worker_ends(self):
        seen = []
        self.m.add_listener(seen.append)
        self.m.jobs = {"x": {"id": "x", "mode": "local_dub", "phase": "dubbing", "_payload": {}, "logs": []}}
        self.m._run_local_dub = Mock()
        self.m._maybe_announce_wipe_batch = Mock()
        self.m._run_item("x")
        self.assertEqual(seen, ["x"])


class EndpointTests(unittest.TestCase):
    def test_recipe_endpoints_and_boot(self):
        with patch.object(paths, "app_dir", return_value=Path(_sandbox.name)):
            from yanyi_app import server
        with patch.object(server, "_warmup_canvas"):
            client = server.create_app().test_client()
        boot = client.get("/api/pipeline/boot").get_json()
        self.assertIn("recipes", boot)
        self.assertEqual([c["label"] for c in boot["columns"]], ["待开始", "处理中", "待复核", "已完成", "失败"])
        created = client.post("/api/pipeline/recipes", json=_recipe(name="接口配方"))
        self.assertEqual(created.status_code, 200, created.get_json())
        rid = created.get_json()["recipe"]["id"]
        upd = client.put(f"/api/pipeline/recipes/{rid}", json={"budget_rmb": 9})
        self.assertEqual(upd.get_json()["recipe"]["budget_rmb"], 9)
        bad = client.post("/api/pipeline/precheck", json={"recipe_id": rid, "sources": [{"path": str(Path(_sandbox.name) / "nope.mp4")}]})
        self.assertEqual(bad.status_code, 200)
        self.assertFalse(bad.get_json()["ok"])
        self.assertEqual(client.delete(f"/api/pipeline/recipes/{rid}").status_code, 200)
        self.assertEqual(client.post("/api/pipeline/batches", json={"recipe_id": "missing", "sources": []}).status_code, 400)


class RealQueueSmokeTest(unittest.TestCase):
    """真实 JobManager 队列 + 假上游：画面清理 1 次、识别 1 次、三种语言各配音 1 次。"""

    def test_end_to_end_with_fake_upstream(self):
        import os
        import shutil
        import time as _time

        from yanyi_app.local_dub.editor import paths_for
        from yanyi_app.local_dub.srt_utils import Cue, save_srt

        calls = {"wipe": 0, "asr": 0, "dub": []}

        def fake_wipe(source, dest_dir, **kw):
            calls["wipe"] += 1
            out = Path(dest_dir) / f"{Path(source).stem}_wiped.mp4"
            shutil.copy2(source, out)
            return out

        def fake_run_local_dub(video, *, work_root, target_lang, stop_after="", glossary=None, **kw):
            p = paths_for(video, work_root, target_lang)
            if not p.zh_srt.is_file():
                calls["asr"] += 1
                save_srt(p.zh_srt, [Cue(1, 0, 1, "保温杯"), Cue(2, 1, 2, "很好")])
            if stop_after == "asr":
                return {"status": "awaiting_edit", "stage": "asr", "work_dir": p.work_dir, "cue_count": 2, "usage": {"asr_seconds": 2}}
            calls["dub"].append((target_lang, tuple(map(tuple, glossary or []))))
            text = {"id": "termos", "ms": "termos", "vi": "bình giữ nhiệt"}[target_lang]
            save_srt(p.tgt_srt, [Cue(1, 0, 1, text), Cue(2, 1, 2, "ok")])
            p.out_video.write_bytes(b"final")
            return {"status": "succeed", "video": p.out_video, "srt": p.tgt_srt, "work_dir": p.work_dir,
                    "usage": {"asr_seconds": 2, "prompt_tokens": 100, "completion_tokens": 20, "tts_chars": 10}}

        source = _video("smoke.mp4", b"source-video")
        recipe = bp.normalize_recipe(_recipe(name="冒烟", languages=["id", "ms", "vi"],
                                             glossary=[{"zh": "保温杯", "id": "termos", "ms": "termos", "vi": "bình giữ nhiệt"}]))
        env = {"DEEPSEEK_API_KEY": "test", "DASHSCOPE_API_KEY": "test", "AZURE_SPEECH_KEY": "test", "AZURE_SPEECH_REGION": "test"}
        with patch.dict(os.environ, env), \
                patch.object(jobs, "wipe_ready", return_value=True), \
                patch.object(jobs, "wipe_video", side_effect=fake_wipe), \
                patch("yanyi_app.local_dub.run_local_dub", side_effect=fake_run_local_dub), \
                patch("yanyi_app.operator.client_mode", return_value=False):
            manager = jobs.JobManager()
            pm = bp.PipelineManager(manager, autostart=True)
            batch = pm.create_batch(recipe, [{"path": str(source), "product": "保温杯"}], name="smoke",
                                    config={"download_dir": str(Path(_sandbox.name) / "dl-smoke")}, probe=_probe(30), balance=0, client_mode=False)
            deadline = _time.time() + 20
            while _time.time() < deadline:
                pm.kick()
                _time.sleep(0.2)
                cur = pm.get(batch["id"])
                if cur["status"] in {"done", "review", "failed"}:
                    break
            cur = pm.public(pm.get(batch["id"]))
        self.assertEqual(cur["status"], "done", json.dumps(cur, ensure_ascii=False)[:1500])
        self.assertEqual(calls["wipe"], 1)
        self.assertEqual(calls["asr"], 1)
        self.assertEqual(sorted(l for l, _ in calls["dub"]), ["id", "ms", "vi"])
        self.assertTrue(all(g for _, g in calls["dub"]))  # 术语表随每种语言下发
        outputs = [o for v in cur["items"][0]["variants"] for o in v["outputs"]]
        names = sorted(Path(o).name for o in outputs)
        self.assertIn("保温杯_印尼站_id.mp4", names)
        self.assertIn("保温杯_越南站_vi.mp4", names)
        self.assertEqual(cur["summary"]["passed"], 3)
        self.assertTrue(cur["notify_pending"])
        self.assertTrue(source.is_file())  # 原始素材不被清理逻辑删除


if __name__ == "__main__":
    unittest.main()
