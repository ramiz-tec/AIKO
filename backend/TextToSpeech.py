import asyncio
import math
import os
import random
import re
import tempfile
import time
from pathlib import Path

import edge_tts
import pygame
from dotenv import dotenv_values


PROJECT_ROOT = Path(__file__).resolve().parents[1]
env_vars = dotenv_values(PROJECT_ROOT / ".env")
AssistantVoice = env_vars.get("AssistantVoice")
DATA_DIR = PROJECT_ROOT / "Data"
SPEECH_FILE = DATA_DIR / "speech.mp3"


async def TextToAudioFile(text) -> None:
    if not AssistantVoice:
        raise RuntimeError("AssistantVoice is not configured in .env.")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=DATA_DIR, suffix=".mp3", delete=False
    ) as temporary_file:
        temporary_path = Path(temporary_file.name)
    try:
        communicate = edge_tts.Communicate(text, AssistantVoice, pitch="+5Hz", rate="+13%")
        await communicate.save(str(temporary_path))
        if temporary_path.stat().st_size == 0:
            raise RuntimeError("Edge TTS produced an empty audio file.")
        os.replace(temporary_path, SPEECH_FILE)
    finally:
        temporary_path.unlink(missing_ok=True)


def _speech_level(text, position_ms, duration_ms):
    if duration_ms <= 0 or position_ms < 0 or position_ms >= duration_ms:
        return 0.0

    segments = []
    for token in re.findall(r"[A-Za-z0-9']+|[,.!?;:]", text.lower()):
        if token[0].isalnum() or token[0] == "'":
            syllables = max(1, len(re.findall(r"[aeiouy]+", token)))
            segments.append((syllables, syllables))
        else:
            segments.append((0.55 if token in ",:;" else 0.9, 0))
    total_weight = sum(weight for weight, _ in segments)
    if not total_weight:
        return 0.0

    target = position_ms / duration_ms * total_weight
    for weight, syllables in segments:
        if target < weight:
            if not syllables:
                return 0.04
            progress = target / weight
            syllable_progress = (progress * syllables) % 1
            return 0.18 + 0.82 * abs(math.sin(math.pi * syllable_progress))
        target -= weight
    return 0.0


def _estimated_speech_duration_ms(text):
    syllables = sum(
        max(1, len(re.findall(r"[aeiouy]+", word.lower())))
        for word in re.findall(r"[A-Za-z0-9']+", text)
    )
    pauses = sum(180 if char in ",:;" else 320 for char in text if char in ".!?;:")
    return max(500, int(syllables / 3.6 * 1000) + pauses)


def StopSpeechPlayback() -> None:
    if pygame.mixer.get_init():
        pygame.mixer.music.stop()


def _prepare_speech_text(text):
    def spell_currency(match):
        amount = match.group(1).replace(",", "")
        dollars, separator, cents = amount.partition(".")
        cents = (cents + "00")[:2] if separator else "00"
        parts = []
        if int(dollars):
            parts.append(
                f"{int(dollars)} dollar{'s' if int(dollars) != 1 else ''}"
            )
        if int(cents):
            parts.append(f"{int(cents)} cent{'s' if int(cents) != 1 else ''}")
        return " and ".join(parts) or "zero dollars"

    text = re.sub(
        r"\$([0-9][0-9,]*(?:\.\d{1,2})?)(?![\d.])",
        spell_currency,
        text,
    )
    text = re.sub(r"(?<!\w)(\d+(?:\.\d+)?)\s*%", r"\1 percent", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*[*+-]\s+", "", text)
    text = re.sub(r"[#@^&*()_+=`~!$%]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    return text.strip()


def _level_reporter(callback):
    warning_logged = False

    def report(level):
        nonlocal warning_logged
        if callback is None:
            return
        try:
            callback(level)
        except Exception as error:
            if not warning_logged:
                print(
                    f"[WARN] Speech-level animation update failed "
                    f"({type(error).__name__}): {error}",
                    flush=True,
                )
                warning_logged = True

    return report


def TTS(Text, func=lambda r=None: True, level_callback=None):
    report_level = _level_reporter(level_callback)
    try:
        try:
            asyncio.run(TextToAudioFile(Text))
        except Exception as edge_error:
            raise RuntimeError(
                f"Edge TTS failed ({type(edge_error).__name__}): {edge_error}"
            ) from edge_error

        if func() is False:
            return True
        pygame.mixer.init()
        pygame.mixer.music.load(str(SPEECH_FILE))
        pygame.mixer.music.set_volume(1.0)
        pygame.mixer.music.play()
        if not pygame.mixer.music.get_busy():
            raise RuntimeError("Audio playback did not start.")

        estimated_duration = _estimated_speech_duration_ms(str(Text))
        playback_started = time.monotonic()
        while pygame.mixer.music.get_busy():
            if func() is False:
                break
            position = pygame.mixer.music.get_pos()
            if position < 0:
                position = int((time.monotonic() - playback_started) * 1000)
            report_level(_speech_level(str(Text), position, estimated_duration))
            pygame.time.Clock().tick(10)

        return True
    finally:
        try:
            report_level(0.0)
            func(False)
        finally:
            if pygame.mixer.get_init():
                pygame.mixer.music.stop()
                pygame.mixer.quit()


def TextToSpeech(Text, func=lambda r=None: True, level_callback=None):
    text = _prepare_speech_text(str(Text))
    sentences = text.split(".")
    responses = [
        "The rest of the result has been printed to the chat screen, kindly check it out sir.",
        "The rest of the text is now on the chat screen, sir, please check it.",
        "You can see the rest of the text on the chat screen, sir.",
        "The remaining part of the text is now on the chat screen, sir.",
        "sir, you'll find more text on the chat screen for you to see.",
        "The rest of the answer is now on the chat screen, sir.",
        "Sir, please look at the chat screen, the rest of the answer is there.",
        "You'll find the complete answer on the chat screen, sir.",
        "The next part of the text is on the chat screen, sir.",
        "Sir, please check the chat screen for more information.",
        "There's more text on the chat screen for you sir.",
        "Sir, take a look at the chat screen for additional information.",
        "You'll find more to read on the chat screen, sir.",
        "Sir, check the chat screen for the rest of the text.",
        "The chat screen has the rest of the text, sir.",
        "There's more to see on the chat screen sir, take a look.",
        "You'll find the complete answer on the chat screen, check it out sir.",
        "Sir, look at the chat screen for the complete answer.",
    ]
    if len(sentences) > 4 and len(text) > 18000:
        spoken_text = ". ".join(sentences[:2]) + ". " + random.choice(responses)
        TTS(spoken_text, func, level_callback)
    else:
        TTS(text, func, level_callback)


if __name__ == "__main__":
    while True:
        TTS(input("Enter the Text:"))
