import threading
import time
import unittest
from unittest.mock import patch

import backend.SpeechToText as speech_to_text
import main


class SpeechControlListenerTests(unittest.TestCase):
    def test_conversation_listening_waits_half_a_second_less_for_a_pause(self):
        source = object()
        observed_thresholds = []

        with (
            patch("backend.SpeechToText.sr.Microphone") as microphone,
            patch("backend.SpeechToText.recognizer") as recognizer,
            patch("backend.SpeechToText.ambient_noise_calibrated", True),
        ):
            microphone.return_value.__enter__.return_value = source
            recognizer.pause_threshold = 0.8
            recognizer.listen.side_effect = lambda *_args, **_kwargs: (
                observed_thresholds.append(recognizer.pause_threshold) or object()
            )
            recognizer.recognize_google.return_value = "hello"

            speech_to_text.SpeechRecognition(update_status=False)

        self.assertEqual(observed_thresholds, [1.3])
        self.assertEqual(recognizer.pause_threshold, 0.8)

    def test_speaking_shows_answering_when_regular_mic_is_off(self):
        with (
            patch("main.GetMicrophoneStatus", return_value="False") as mic_status,
            patch("main.SetAssistantStatus") as set_status,
            patch("main.threading.Thread") as create_thread,
            patch("main.TextToSpeech"),
        ):
            main._speak_text("A response.")

        mic_status.assert_called_once()
        create_thread.assert_called_once()
        create_thread.return_value.start.assert_called_once()
        set_status.assert_any_call("Answering...")
        set_status.assert_any_call("Available...")

    def test_pause_interrupts_normal_answer_speech(self):
        stopped_during_playback = threading.Event()

        def wait_for_speech_to_stop(_text, func, **_kwargs):
            deadline = time.monotonic() + 2
            while func() and time.monotonic() < deadline:
                time.sleep(0.01)
            stopped_during_playback.set()

        with (
            patch("main.SpeechRecognition", return_value="pause."),
            patch("main.GetMicrophoneStatus", return_value="False"),
            patch("main.SetAssistantStatus"),
            patch("main.StopSpeechPlayback") as stop_playback,
            patch("main.TextToSpeech", side_effect=wait_for_speech_to_stop),
        ):
            main._speak_text("A normal answer.")

        self.assertTrue(stopped_during_playback.is_set())
        self.assertTrue(main._speech_stopped.is_set())
        stop_playback.assert_called_once_with()

    def test_pause_command_is_listened_for_when_regular_microphone_is_off(self):
        stop_listening = threading.Event()
        speech_stopped = threading.Event()

        def microphone_status():
            stop_listening.set()
            return "False"

        with (
            patch("main.GetMicrophoneStatus", side_effect=microphone_status) as mic_status,
            patch("main.SpeechRecognition", return_value="pause.") as recognize,
            patch("main.SetAssistantStatus"),
        ):
            main._listen_for_speech_controls(stop_listening, speech_stopped)

        self.assertTrue(speech_stopped.is_set())
        mic_status.assert_not_called()
        recognize.assert_called_once()

    def test_non_command_audio_does_not_disable_pause_listening_during_speech(self):
        stop_listening = threading.Event()
        speech_stopped = threading.Event()

        with (
            patch("main.GetMicrophoneStatus", return_value="True"),
            patch(
                "main.SpeechRecognition",
                side_effect=["background sound", "pause."],
            ) as recognize,
            patch("main.SetAssistantStatus"),
        ):
            main._listen_for_speech_controls(
                stop_listening,
                speech_stopped,
            )

        self.assertTrue(speech_stopped.is_set())
        self.assertEqual(recognize.call_count, 2)
        recognize.assert_called_with(
            timeout=1,
            phrase_time_limit=2,
            update_status=False,
            pause_threshold=0.8,
        )

    def test_only_stop_phrases_interrupt_and_other_speech_is_ignored(self):
        stop_listening = threading.Event()
        speech_stopped = threading.Event()
        phrases = ["thanks", "shut up", "stop talking"]

        def recognize(**_kwargs):
            phrase = phrases.pop(0)
            if not phrases:
                stop_listening.set()
            return phrase

        with (
            patch("main.GetMicrophoneStatus", return_value="True"),
            patch("main.SpeechRecognition", side_effect=recognize),
            patch("main.SetAssistantStatus"),
            patch("main._acknowledge_active_reminder") as acknowledge,
        ):
            main._listen_for_speech_controls(stop_listening, speech_stopped)

        self.assertFalse(speech_stopped.is_set())
        acknowledge.assert_not_called()

    def test_workspace_and_non_workspace_commands_keep_their_own_routing(self):
        self.assertEqual(
            main._classify_query("select project bridge"),
            "workspace open_project bridge",
        )
        self.assertEqual(
            main._classify_query("create new tab"),
            "desktop new_tab",
        )
        self.assertEqual(
            main._classify_query(
                "remind me to update that part of the code later"
            ),
            "reminder remind me to update that part of the code later",
        )
        self.assertEqual(
            main._classify_query(
                "set me a reminder to update that part of the code later"
            ),
            "reminder set me a reminder to update that part of the code later",
        )
        self.assertEqual(
            main._classify_query("I want to work on a new design of a chair"),
            "workspace create a chair",
        )
        self.assertEqual(
            main._classify_query("what am I working on"),
            "workspace describe",
        )
        self.assertEqual(
            main._classify_query("what is on my workbench"),
            "workspace describe",
        )
        self.assertEqual(
            main._classify_query("go back to project bridge"),
            "workspace open_project bridge",
        )

    def test_google_open_and_search_strip_request_filler_from_query(self):
        with patch.object(main, "_google_search_pending", False):
            self.assertEqual(main._classify_query("open Google"), "open google")
            self.assertEqual(
                main._classify_query(
                    "open google let me see what the weather looks like"
                ),
                "google search weather",
            )
            self.assertEqual(
                main._classify_query(
                    "open google let me see what th weather looks like"
                ),
                "google search weather",
            )
            self.assertEqual(
                main._classify_query(
                    "open google and search for the weather in Seattle"
                ),
                "google search weather in Seattle",
            )
            self.assertEqual(
                main._classify_query("search for weather in Seattle on Google"),
                "google search weather in Seattle",
            )

    def test_google_followup_is_used_as_the_search_query(self):
        with patch.object(main, "_google_search_pending", True):
            self.assertEqual(
                main._classify_query("what's the weather in Seattle?"),
                "google search weather in Seattle",
            )
            self.assertFalse(main._google_search_pending)

    def test_google_followup_can_repeat_open_google_without_searching_that_phrase(self):
        with patch.object(main, "_google_search_pending", True):
            self.assertEqual(main._classify_query("open Google"), "open google")
            self.assertFalse(main._google_search_pending)


if __name__ == "__main__":
    unittest.main()
