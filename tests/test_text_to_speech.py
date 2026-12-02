import unittest
from unittest.mock import Mock, patch

from backend.TextToSpeech import StopSpeechPlayback, TTS, TextToSpeech


class TextToSpeechTests(unittest.TestCase):
    def test_stop_speech_playback_stops_the_active_mixer(self):
        with patch("backend.TextToSpeech.pygame") as pygame:
            pygame.mixer.get_init.return_value = True

            StopSpeechPlayback()

        pygame.mixer.music.stop.assert_called_once_with()

    def test_stop_speech_playback_is_safe_when_audio_is_not_initialized(self):
        with patch("backend.TextToSpeech.pygame") as pygame:
            pygame.mixer.get_init.return_value = None

            StopSpeechPlayback()

        pygame.mixer.music.stop.assert_not_called()

    def test_speech_skips_markdown_symbols_and_speaks_currency_and_percent(self):
        with patch("backend.TextToSpeech.TTS") as speak:
            TextToSpeech("# Tasks\n* Buy this for $4.50!\n* Reduce it by 30%.")

        self.assertEqual(
            speak.call_args.args[0],
            "Tasks\nBuy this for 4 dollars and 50 cents\nReduce it by 30 percent.",
        )

    def test_configured_edge_voice_is_used_on_windows(self):
        with (
            patch("backend.TextToSpeech.os.name", "nt"),
            patch("backend.TextToSpeech.asyncio.run") as run,
            patch("backend.TextToSpeech.TextToAudioFile", new=Mock()),
            patch("backend.TextToSpeech.pygame") as pygame,
        ):
            pygame.mixer.music.get_busy.side_effect = [True, False]
            pygame.mixer.music.get_pos.return_value = 0
            pygame.mixer.get_init.return_value = True

            TTS("Hello there.")

        run.assert_called_once()
        pygame.mixer.music.play.assert_called_once_with()

    def test_edge_audio_uses_pygame_for_playback_and_cleanup(self):
        should_continue = Mock(return_value=True)
        with (
            patch("backend.TextToSpeech.os.name", "posix"),
            patch("backend.TextToSpeech.asyncio.run"),
            patch("backend.TextToSpeech.TextToAudioFile", new=Mock()),
            patch("backend.TextToSpeech.pygame") as pygame,
        ):
            pygame.mixer.music.get_busy.side_effect = [True, True, False]
            pygame.mixer.music.get_pos.return_value = 0
            pygame.mixer.get_init.return_value = True

            self.assertTrue(TTS("Hello there.", should_continue))

        pygame.mixer.init.assert_called_once_with()
        pygame.mixer.music.play.assert_called_once_with()
        pygame.mixer.music.stop.assert_called_once_with()
        pygame.mixer.quit.assert_called_once_with()
        should_continue.assert_any_call(False)

    def test_edge_playback_stops_when_pause_is_requested(self):
        should_continue = Mock(side_effect=[True, False, None])
        with (
            patch("backend.TextToSpeech.asyncio.run"),
            patch("backend.TextToSpeech.TextToAudioFile", new=Mock()),
            patch("backend.TextToSpeech.pygame") as pygame,
        ):
            pygame.mixer.music.get_busy.return_value = True
            pygame.mixer.get_init.return_value = True

            TTS("A longer answer.", should_continue)

        pygame.mixer.music.stop.assert_called_once_with()
        pygame.mixer.quit.assert_called_once_with()
        self.assertEqual(pygame.mixer.music.get_busy.call_count, 2)


if __name__ == "__main__":
    unittest.main()
