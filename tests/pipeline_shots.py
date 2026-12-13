"""1.4.0 界面截图（离线假数据）：工作区、流水线、字幕校对（复核）、任务、设置。

python tests/pipeline_shots.py <输出目录>
- 可写目录指向临时目录，写入假配方/批次/任务/字幕；YANYI_PIPELINE_DRIVER=0 不推进批次、不提交任何处理。
- 需要 Python Playwright（chromium）和 ffmpeg（生成一段测试画面）。
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["YANYI_ENABLE_CANVAS"] = "0"
os.environ["YANYI_PIPELINE_DRIVER"] = "0"

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "output" / "pipeline-shots")
OUT.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="zhenxu-shots-"))
DATA = TMP / "data"
DATA.mkdir(parents=True)
MEDIA = TMP / "media"
MEDIA.mkdir()


def make_video(path: Path, color: str) -> None:
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=360x640:d=6",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-vf",
         "drawtext=text='DEMO':fontcolor=white:fontsize=48:x=(w-text_w)/2:y=(h-text_h)/2",
         "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)],
        check=False,
    )
    if not path.is_file():  # 没有 drawtext 字体时退回纯色
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=360x640:d=6",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-shortest", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)


review_video = MEDIA / "保温杯_clean.mp4"
make_video(review_video, "0x2b3a55")
done_video = MEDIA / "done.mp4"
make_video(done_video, "0x3a5a40")

with patch("yanyi_app.paths.app_dir", return_value=TMP):
    from yanyi_app.local_dub.editor import paths_for
    from yanyi_app.local_dub.srt_utils import Cue, save_srt

    p = paths_for(review_video, DATA / "local_dub", "id")
    zh = ["这款保温杯真的太好用了", "早上装的热水晚上还是烫的", "杯盖是一键弹开的设计", "单手就能打开喝水", "保温杯现在下单还送杯套", "点击下方链接马上购买"]
    tgt = ["Termos ini benar-benar praktis", "Air panas pagi hari masih panas sampai malam, luar biasa sekali", "Tutupnya didesain sekali tekan langsung terbuka",
           "Cukup satu tangan 打开 untuk minum", "Pesan sekarang gratis sarung botol", "Klik tautan di bawah untuk beli sekarang"]
    save_srt(p.zh_srt, [Cue(i + 1, i * 1.0, i * 1.0 + 0.95, t) for i, t in enumerate(zh)])
    save_srt(p.tgt_srt, [Cue(i + 1, i * 1.0, i * 1.0 + 0.95, t) for i, t in enumerate(tgt)])

recipe = {
    "id": "rcp001", "name": "大促 · 东南亚四站",
    "languages": [{"code": c, "voice": "auto", "voice_gender": "auto", "site": s} for c, s in (("id", "印尼站"), ("ms", "马来站"), ("th", "泰国站"), ("vi", "越南站"))],
    "glossary": [{"zh": "保温杯", "id": "termos", "ms": "termos", "th": "กระติกน้ำ", "vi": "bình giữ nhiệt"}, {"zh": "杯套", "id": "sarung botol", "vi": "túi bình"}],
    "bgm": "drop", "naming": "{商品}_{站点}_{语言}", "budget_rmb": 60.0,
    "wipe": {"enabled": True, "mode": "sel_area", "region": None}, "add_subtitle": True, "subtitle_pos_y": 0.2,
    "created_at": "2026-12-12T20:10:00", "updated_at": "2026-12-12T20:10:00",
}
recipe2 = dict(recipe, id="rcp002", name="越南站 · 单语", languages=[recipe["languages"][3]], glossary=[], budget_rmb=20.0)

QC_REVIEW = {
    "passed": False, "checked_at": "2026-12-13T08:12:00", "first_index": 2, "flagged_sentences": [2, 4, 5],
    "flags": [
        {"index": 2, "rule": "speedup", "label": "配音加速过快", "detail": "实际语速 1.42×（上限 1.30×）"},
        {"index": 4, "rule": "cjk", "label": "译文残留中文", "detail": "残留「打开」"},
        {"index": 5, "rule": "glossary", "label": "术语未使用", "detail": "保温杯 → termos"},
    ],
    "notes": ["识别服务未返回句级置信度，置信度检查已跳过"],
}


def variant(lang, status, **kw):
    site = {"id": "印尼站", "ms": "马来站", "th": "泰国站", "vi": "越南站"}[lang]
    base = {"lang": lang, "site": site, "voice": "auto", "voice_gender": "auto", "job_id": "", "status": status, "qc": {},
            "outputs": [], "cost_rmb": 0.0, "charged": [], "retries": 0, "error": ""}
    if status == "passed":
        base.update(qc={"passed": True, "flags": [], "checked_at": "2026-12-13T08:00:00"}, cost_rmb=0.31,
                    outputs=[f"D:/成片/流水线/大促_1212/{site}/x_{site}_{lang}.mp4", f"D:/成片/流水线/大促_1212/{site}/x_{site}_{lang}.srt"])
    base.update(kw)
    return base


def item(seq, product, dur, status, variants, **kw):
    row = {"id": f"it{seq:03d}", "seq": seq, "product": product, "source_path": str(MEDIA / f"{product}.mp4"), "name": f"{product}.mp4",
           "duration": dur, "wipe": True, "split_of": "", "status": status, "clean_path": "", "wipe_job_id": "", "asr_job_id": "",
           "error": "", "retries": 0, "est": {}, "variants": variants}
    row.update(kw)
    return row


L4 = ["id", "ms", "th", "vi"]
batch_running = {
    "id": "bat001", "name": "大促_1212_晚间批", "recipe": recipe, "status": "running", "pause_reason": "",
    "created_at": "2026-12-12T22:30:00", "updated_at": "2026-12-13T08:12:00", "finished_at": "",
    "budget_rmb": 60.0, "est_total_rmb": 14.86, "spent_rmb": 6.42, "inflight": {}, "work_dir": str(TMP / "data/pipeline/bat001"),
    "export_dir": "D:/成片/流水线/大促_1212_晚间批", "notify_pending": False, "notified_at": "",
    "items": [
        item(1, "保温杯", 48.2, "dubbing", [variant("id", "review", job_id="rev001", qc=QC_REVIEW, cost_rmb=0.33),
                                         variant("ms", "passed"), variant("th", "passed"), variant("vi", "passed")]),
        item(2, "折叠收纳箱", 37.5, "dubbing", [variant("id", "passed"), variant("ms", "processing", message="正在合成配音… 18/26", percent=72),
                                           variant("th", "processing", message="正在翻译成泰语（DeepSeek）…", percent=46), variant("vi", "passed")]),
        item(3, "儿童保温饭盒", 55.0, "dubbing", [variant("id", "passed"), variant("ms", "passed"),
                                            variant("th", "failed", error="第 7 句配音失败：疑似吞字，已自动重试 2 次", retries=2), variant("vi", "processing", message="正在对齐配音时间轴…", percent=88)]),
        item(4, "厨房置物架", 61.3, "wiping", [variant(l, "pending") for l in L4], percent=64, message="画面清理中 64%"),
        item(5, "车载手机支架", 29.8, "pending", [variant(l, "pending") for l in L4]),
        item(6, "电动牙刷", 42.0, "asr", [variant(l, "pending") for l in L4], percent=30),
    ],
}
batch_done = dict(batch_running, id="bat000", name="双十二预热批", status="done", spent_rmb=3.12, est_total_rmb=3.6,
                  created_at="2026-12-10T21:00:00", finished_at="2026-12-11T01:40:00",
                  items=[item(1, "雨伞", 33.0, "done", [variant(l, "passed") for l in L4]), item(2, "颈枕", 40.0, "done", [variant(l, "passed") for l in L4])])
batch_paused = dict(batch_running, id="bat002", name="越南站补单", recipe=recipe2, status="paused", spent_rmb=19.6, budget_rmb=20.0,
                    pause_reason="花费将超过单批预算 ¥20.00（已花 ¥19.60）", created_at="2026-12-13T07:50:00",
                    items=[item(1, "收纳袋", 120.0, "dubbing", [variant("vi", "passed")]), item(2, "手持风扇", 95.0, "pending", [variant("vi", "pending")])])
(DATA / "pipeline_recipes.json").write_text(json.dumps([recipe, recipe2], ensure_ascii=False), encoding="utf-8")
(DATA / "pipeline_batches.json").write_text(json.dumps([batch_paused, batch_running, batch_done], ensure_ascii=False), encoding="utf-8")

jobs = [
    {"id": "rev001", "kind": "translate", "mode": "local_dub", "phase": "awaiting_edit", "percent": 100, "task_name": "保温杯 · 印尼语",
     "label": "保温杯_clean.mp4", "target_lang": "id", "source_lang": "zh", "created_at": "2026-12-12T22:31:00", "dub_mode": "manual",
     "editor_stage": "translate", "message": "自动质检：3 处需复核（3 句）",
     "cost": {"total_rmb": 0.33, "total_text": "¥0.33", "asr_rmb": 0.04, "translate_rmb": 0.01, "tts_rmb": 0.28},
     "_payload": {"mode": "local_dub", "file_path": str(review_video), "target_lang": "id", "task_name": "保温杯 · 印尼语",
                  "_pipeline": {"batch_id": "bat001", "item_id": "it001", "lang": "id", "stage": "dub"}}},
    {"id": "job002", "kind": "translate", "mode": "local_dub", "phase": "dubbing", "percent": 72, "task_name": "折叠收纳箱 · 马来语",
     "label": "折叠收纳箱.mp4", "target_lang": "ms", "created_at": "2026-12-12T22:40:00", "dub_mode": "auto", "message": "正在合成配音… 18/26",
     "_payload": {"mode": "local_dub", "file_path": str(done_video), "target_lang": "ms", "_pipeline": {"batch_id": "bat001", "item_id": "it002", "lang": "ms", "stage": "dub"}}},
    {"id": "job003", "kind": "translate", "mode": "local_dub", "phase": "translating", "percent": 46, "task_name": "折叠收纳箱 · 泰语",
     "label": "折叠收纳箱.mp4", "target_lang": "th", "created_at": "2026-12-12T22:41:00", "dub_mode": "auto",
     "_payload": {"mode": "local_dub", "file_path": str(done_video), "target_lang": "th", "_pipeline": {"batch_id": "bat001", "item_id": "it002", "lang": "th", "stage": "dub"}}},
]
(DATA / "jobs.json").write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")

ready_dir = TMP / "downloads" / "ready"
ready_dir.mkdir(parents=True)
assets = []
for i, (name, lang) in enumerate((("雨伞_印尼站_id", "id"), ("雨伞_越南站_vi", "vi"), ("颈枕_泰国站_th", "th"))):
    f = TMP / "downloads" / f"{name}.mp4"
    f.write_bytes(done_video.read_bytes())
    src = ready_dir / f"{name}_ready.mp4"
    src.write_bytes(done_video.read_bytes())
    assets.append({"id": f"as{i}", "name": name, "path": str(src), "status": "dubbed", "files": [str(f)], "target_lang": lang,
                   "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "dubbed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "cost": {"total_rmb": 0.31, "total_text": "¥0.31"}, "source": "upload"})
(DATA / "ready_assets.json").write_text(json.dumps(assets, ensure_ascii=False), encoding="utf-8")

with patch("yanyi_app.paths.app_dir", return_value=TMP):
    from yanyi_app import server

    app = server.create_app()

PORT = 8813
threading.Thread(target=lambda: app.run(host="127.0.0.1", port=PORT, threaded=True, use_reloader=False), daemon=True).start()
time.sleep(1.2)

from playwright.sync_api import sync_playwright  # noqa: E402

shots = []
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(f"http://127.0.0.1:{PORT}/")
    page.wait_for_function("document.body.dataset.view === 'desk'")
    page.wait_for_timeout(900)

    def shot(name):
        path = OUT / name
        page.screenshot(path=str(path))
        shots.append(str(path))

    shot("01-工作区.png")
    page.locator('.desk-rail [data-view="pipeline"]').click()
    page.wait_for_function("document.body.dataset.view === 'pipeline'")
    page.wait_for_selector(".pl-batch")
    page.locator('[data-pl-batch="bat001"]').click()
    page.wait_for_timeout(500)
    shot("02-流水线-看板.png")
    page.locator('[data-pl-col="review"]').click()
    page.wait_for_timeout(300)
    shot("03-流水线-待复核.png")
    page.locator("[data-pl-review]").first.click()
    page.wait_for_selector("#editor-modal:not(.hidden)")
    page.wait_for_timeout(900)
    shot("04-字幕校对-复核.png")
    page.locator("#editor-modal-close").click()
    page.wait_for_timeout(200)
    page.locator('[data-pl-batch="bat002"]').click()
    page.wait_for_timeout(300)
    shot("05-流水线-预算暂停.png")
    page.locator("#pl-new-recipe").click()
    page.wait_for_timeout(400)
    shot("06-流水线-配方.png")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    page.locator("#pl-new-batch").click()
    page.wait_for_timeout(300)
    page.evaluate("""() => {
      const P = window.PipelineUI.state;
      P.sources = [{path: 'D:/素材/保温杯.mp4', name: '保温杯.mp4', product: '保温杯', origin: 'file', decision: ''},
                   {path: 'D:/素材/直播切片_长.mp4', name: '直播切片_长.mp4', product: '直播切片', origin: 'link', decision: ''},
                   {path: 'D:/素材/收纳箱.mov', name: '收纳箱.mov', product: '收纳箱', origin: 'file', decision: ''}];
      P.precheck = {ok: false, languages: ['id','ms','th','vi'], total_rmb: 3.42, budget_rmb: 60, client_mode: true, balance_rmb: 128.5, unresolved: 1,
        batch_blocks: [], items: [
          {index:0, name:'保温杯.mp4', product:'保温杯', duration:48.2, format:'mov,mp4/h264/aac', est:{total_rmb:1.12}, warnings:[], options:[]},
          {index:1, name:'直播切片_长.mp4', product:'直播切片', duration:912, format:'mov,mp4/h264/aac', blocked:'时长 912 秒，超过画面清理上限 600 秒', options:['split','skip_wipe','remove'], est:{total_rmb:0}},
          {index:2, name:'收纳箱.mov', product:'收纳箱', duration:37.5, format:'mov,mp4/hevc/aac', est:{total_rmb:0.87}, warnings:[], options:[]}]};
    }""")
    page.evaluate("() => window.PipelineUI.renderPrecheck()")
    page.wait_for_timeout(300)
    shot("07-流水线-新建批次预检.png")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    page.evaluate("setView('dub-edit')")
    page.wait_for_timeout(700)
    shot("08-字幕校对-列表.png")
    page.locator('.desk-rail [data-studio-open="tasks"]').click()
    page.wait_for_timeout(700)
    shot("09-任务.png")
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    page.evaluate("setView('tasks')")
    page.wait_for_timeout(900)
    shot("10-成片.png")
    page.evaluate("setView('settings')")
    page.wait_for_timeout(600)
    shot("11-设置.png")
    page.evaluate("setView('wipe')")
    page.wait_for_timeout(600)
    shot("12-画面清理.png")
    overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
    browser.close()

print(json.dumps({"shots": shots, "page_errors": errors, "horizontal_overflow_settings": overflow}, ensure_ascii=False, indent=2))
