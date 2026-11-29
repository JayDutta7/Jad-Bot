"""Modernized Voice Stack for Jad-Bot:
Re-exports the centralized AudioManager, VoiceEngine, and singletons from src.audio.voice.
"""
from src.audio.voice import AudioManager, VoiceEngine, get_audio_manager, get_voice

__all__ = ["AudioManager", "VoiceEngine", "get_audio_manager", "get_voice"]
