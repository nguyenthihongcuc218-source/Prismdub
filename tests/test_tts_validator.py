"""Offline checks for TTS duration validation and boundary silence detection."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from yanyi_app.local_dub import tts_validator


class TtsQualityTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.audio = Path(self.temp_dir.name) / "voice.mp3"
        self.audio.write_bytes(b"x" * 200)

    def check(self, total, speech, text="Douyin.", **kwargs):
        with patch.object(tts_validator, "get_audio_duration", return_value=total), \
                patch.object(tts_validator, "get_speech_duration", return_value=speech) as detect:
            result = tts_validator.check_tts_quality(
                self.audio, text, lang="vi", rate=1.2, **kwargs
            )
        return result, detect

    def test_douyin_with_azure_tail_silence_passes(self):
        result, detect = self.check(1.872, 0.498)
        self.assertEqual(result, (True, ""))
        detect.assert_called_once_with(self.audio, total_duration=1.872)

    def test_douyin_continuous_overlong_speech_still_fails(self):
        (ok, reason), detect = self.check(1.872, 1.872)
        self.assertFalse(ok)
        self.assertIn("明显长于", reason)
        detect.assert_called_once_with(self.audio, total_duration=1.872)

    def test_long_sentence_real_overlength_still_fails(self):
        text = "a" * 144  # Expected duration is 10 seconds at rate=1.2.
        (ok, reason), detect = self.check(40.0, 39.0, text)
        self.assertFalse(ok)
        self.assertIn("明显长于", reason)
        detect.assert_called_once_with(self.audio, total_duration=40.0)

    def test_tail_silence_cannot_hide_truncated_speech(self):
        text = "a" * 144
        (ok, reason), detect = self.check(40.0, 1.0, text)
        self.assertFalse(ok)
        self.assertIn("明显短于", reason)
        detect.assert_called_once_with(self.audio, total_duration=40.0)

    def test_silence_only_audio_fails_recheck(self):
        (ok, _), detect = self.check(1.872, 0.0)
        self.assertFalse(ok)
        detect.assert_called_once()

    def test_failed_silence_probe_preserves_overlength_rejection(self):
        (ok, reason), detect = self.check(1.872, None)
        self.assertFalse(ok)
        self.assertIn("明显长于", reason)
        detect.assert_called_once()

    def test_first_six_real_cues_pass_without_silence_probe(self):
        cases = [
            ("Ăn ăn ăn tôi dán dán dán ăn ăn ăn tôi dán dán dán ăn ăn ăn tôi dán dán dán.", 4.392),
            ("Tôi tưởng cái này lại là tiền ngu, chủ yếu là chỗ này chắc cũng tốn không ít.", 3.912),
            ("Cái này là chị tôi tập yoga cho tôi, xé một cái đặt một cái rồi dán một cái, trời ơi, sao tôi không phát hiện sớm hơn?", 6.672),
            ("Tôi cũng đào thành phần mới biết, bên trong chính là bài thuốc của ông bà ta nấu thành viên nén, bên trong có ngải cứu, tiêu Tứ Xuyên, long nhãn đều là những thứ rất thân thiện với chỗ này.", 9.000),
            ("Và bạn nhìn đánh giá với doanh số của nó, là biết nó thật sự có chút đồ.", 3.960),
            ("Chỉ cần bạn giống tôi vừa muốn cái này vừa muốn cái kia, thật sự phải thử một lần.", 4.320),
        ]
        for index, (text, total) in enumerate(cases, 1):
            with self.subTest(cue=index):
                result, detect = self.check(total, None, text)
                self.assertEqual(result, (True, ""))
                detect.assert_not_called()

    def test_short_ratio_fails_without_silence_probe(self):
        (ok, reason), detect = self.check(1.0, None, "a" * 144)
        self.assertFalse(ok)
        self.assertIn("明显短于", reason)
        detect.assert_not_called()

    def test_missing_and_small_files_fail_before_duration_probe(self):
        for size in (None, 0, 99):
            with self.subTest(size=size):
                if size is None:
                    self.audio.unlink(missing_ok=True)
                else:
                    self.audio.write_bytes(b"x" * size)
                with patch.object(tts_validator, "get_audio_duration") as duration, \
                        patch.object(tts_validator, "get_speech_duration") as detect:
                    ok, reason = tts_validator.check_tts_quality(self.audio, "Douyin.", lang="vi")
                self.assertFalse(ok)
                self.assertTrue(reason)
                duration.assert_not_called()
                detect.assert_not_called()

    def test_too_short_audio_still_fails(self):
        for total, text in ((0.05, "Douyin."), (0.3, "a" * 20)):
            with self.subTest(total=total):
                (ok, reason), detect = self.check(total, None, text)
                self.assertFalse(ok)
                self.assertIn("过短", reason)
                detect.assert_not_called()

    def test_boundary_silence_recheck_applies_to_all_languages_and_rates(self):
        texts = {
            "id": "Selamat pagi.",
            "ms": "Selamat pagi.",
            "th": "สวัสดีตอนเช้าครับ",
            "vi": "Chào buổi sáng.",
        }
        for lang, text in texts.items():
            for rate in (0.85, 1.0, 1.2, 2.0):
                with self.subTest(lang=lang, rate=rate):
                    expected = tts_validator.estimate_speech_duration(text, lang) / rate
                    self.assertGreaterEqual(expected, 0.3)
                    total = expected * 4.0
                    with patch.object(tts_validator, "get_audio_duration", return_value=total), \
                            patch.object(tts_validator, "get_speech_duration", return_value=expected) as detect:
                        result = tts_validator.check_tts_quality(self.audio, text, lang=lang, rate=rate)
                    self.assertEqual(result, (True, ""))
                    detect.assert_called_once_with(self.audio, total_duration=total)

    def test_true_overlength_is_rejected_for_all_languages_and_rates(self):
        for lang in ("id", "ms", "th", "vi"):
            for rate in (0.85, 1.0, 1.2, 2.0):
                with self.subTest(lang=lang, rate=rate):
                    text = "a" * 30
                    total = tts_validator.estimate_speech_duration(text, lang) / rate * 4.0
                    with patch.object(tts_validator, "get_audio_duration", return_value=total), \
                            patch.object(tts_validator, "get_speech_duration", return_value=total) as detect:
                        ok, reason = tts_validator.check_tts_quality(self.audio, text, lang=lang, rate=rate)
                    self.assertFalse(ok)
                    self.assertIn("明显长于", reason)
                    detect.assert_called_once_with(self.audio, total_duration=total)


class SpeechDurationTests(unittest.TestCase):
    def setUp(self):
        self.audio = Path("test-voice.mp3")

    def detect(self, total, stderr="", returncode=0):
        result = Mock(returncode=returncode, stdout="", stderr=stderr)
        with patch("yanyi_app.local_dub.audio._which_exe", return_value="ffmpeg"), \
                patch.object(tts_validator.subprocess, "run", return_value=result) as run:
            duration = tts_validator.get_speech_duration(self.audio, total_duration=total)
        run.assert_called_once()
        return duration

    def test_real_short_cue_boundary_silence(self):
        stderr = "\n".join([
            "[silencedetect @ 0] silence_start: 0",
            "[silencedetect @ 0] silence_end: 0.107542 | silence_duration: 0.107542",
            "[silencedetect @ 0] silence_start: 0.6055",
            "[silencedetect @ 0] silence_end: 1.872 | silence_duration: 1.2665",
        ])
        self.assertAlmostEqual(self.detect(1.872, stderr), 0.497958, places=5)

    def test_internal_silence_is_part_of_speech_span(self):
        stderr = "\n".join([
            "silence_start: 0",
            "silence_end: 0.25 | silence_duration: 0.25",
            "silence_start: 2",
            "silence_end: 3 | silence_duration: 1",
            "silence_start: 7.5",
            "silence_end: 10 | silence_duration: 2.5",
        ])
        self.assertAlmostEqual(self.detect(10.0, stderr), 7.25)

    def test_only_internal_silence_does_not_reduce_duration(self):
        self.assertEqual(self.detect(10.0, "silence_start: 2\nsilence_end: 3 | silence_duration: 1"), 10.0)

    def test_no_silence_preserves_duration(self):
        self.assertEqual(self.detect(1.872), 1.872)

    def test_silence_only_returns_zero(self):
        self.assertEqual(self.detect(2.0, "silence_start: 0\nsilence_end: 2 | silence_duration: 2"), 0.0)

    def test_unclosed_tail_silence_extends_to_total_duration(self):
        stderr = "\n".join([
            "silence_start: 0",
            "silence_end: 0.2 | silence_duration: 0.2",
            "silence_start: 0.5",
            "silence_end: 0.8 | silence_duration: 0.3",
            "silence_start: 1.5",
        ])
        self.assertAlmostEqual(self.detect(2.0, stderr), 1.3)

    def test_ffmpeg_error_returns_none(self):
        self.assertIsNone(self.detect(1.872, "cannot decode input", returncode=1))

    def test_ffmpeg_timeout_returns_none(self):
        with patch("yanyi_app.local_dub.audio._which_exe", return_value="ffmpeg"), \
                patch.object(tts_validator.subprocess, "run", side_effect=subprocess.TimeoutExpired("ffmpeg", 10)):
            self.assertIsNone(tts_validator.get_speech_duration(self.audio, total_duration=1.872))


if __name__ == "__main__":
    unittest.main()
