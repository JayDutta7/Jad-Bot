"""Modernized Voice Stack for Jad-Bot:
Re-exports the hardened VoiceEngine and helpers from src.audio.voice.
"""
from src.audio.voice import VoiceEngine, get_voice

__all__ = ["VoiceEngine", "get_voice"]
