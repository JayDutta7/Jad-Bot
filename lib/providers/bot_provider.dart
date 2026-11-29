import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:http/http.dart' as http;
import '../models/bot_models.dart';

class BotNotifier extends Notifier<BotStatusState> {
  Timer? _inactivityTimer;
  Timer? _pollingTimer;
  Timer? _clapConfirmTimer;
  final List<DateTime> _recentClaps = [];
  String _apiToken = '';

  @override
  BotStatusState build() {
    _startPolling();
    ref.onDispose(() {
      _inactivityTimer?.cancel();
      _pollingTimer?.cancel();
      _clapConfirmTimer?.cancel();
    });

    final defaultUrl = kIsWeb ? 'http://localhost:8000' : 'http://10.0.2.2:8000';
    return BotStatusState(
      serverUrl: defaultUrl,
      transcript: [
        ChatMessage(
          sender: 'bot',
          text: 'JAD is in STANDBY mode. Say "Hello, Jad", "Hi, Jad", "Wakeup, Jad", "Hey, Jad", or "Jad" to wake me up!',
        ),
      ],
    );
  }

  Map<String, String> _buildHeaders({bool isJson = false}) {
    final headers = <String, String>{};
    if (isJson) {
      headers['Content-Type'] = 'application/json';
    }
    if (_apiToken.isNotEmpty) {
      headers['X-JAD-Token'] = _apiToken;
    }
    return headers;
  }

  void setApiToken(String token) {
    _apiToken = token.trim();
  }

  void _startPolling() {
    _pollingTimer?.cancel();
    _pollingTimer = Timer.periodic(const Duration(seconds: 4), (_) {
      checkServerHealth();
    });
  }

  void resetInactivityTimer() {
    _inactivityTimer?.cancel();
    if (state.mode == BotMode.active) {
      _inactivityTimer = Timer(const Duration(seconds: 60), () {
        if (state.mode == BotMode.active) {
          goToSleep('Inactivity timeout (60s) reached.');
        }
      });
    }
  }

  Future<void> checkServerHealth() async {
    try {
      final uri = Uri.parse('${state.serverUrl}/api/status');
      final res = await http.get(uri, headers: _buildHeaders()).timeout(const Duration(seconds: 2));
      if (res.statusCode == 200) {
        final data = jsonDecode(res.body) as Map<String, dynamic>;
        final agentState = data['agent_state'] as String? ?? 'idle';
        AgentActivity act = AgentActivity.idle;
        if (agentState == 'listening') act = AgentActivity.listening;
        if (agentState == 'thinking') act = AgentActivity.thinking;
        if (agentState == 'speaking') act = AgentActivity.speaking;
        if (agentState == 'ringing') act = AgentActivity.ringing;

        final serverMode = data['mode'] as String?;
        BotMode updatedMode = state.mode;
        if (serverMode == 'STANDBY') updatedMode = BotMode.standby;
        if (serverMode == 'ACTIVE') updatedMode = BotMode.active;
        if (serverMode == 'ALARM' || data['is_ringing'] == true) updatedMode = BotMode.alarm;

        final alarmHour = data['alarm_hour'] as int? ?? state.alarmHour;
        final alarmMinute = data['alarm_minute'] as int? ?? state.alarmMinute;

        state = state.copyWith(
          isConnected: true,
          activity: act,
          mode: updatedMode,
          alarmHour: alarmHour,
          alarmMinute: alarmMinute,
        );
      } else {
        state = state.copyWith(isConnected: false);
      }
    } catch (_) {
      if (state.isConnected) {
        state = state.copyWith(isConnected: false);
      }
    }
  }

  void setServerUrl(String url) {
    state = state.copyWith(serverUrl: url.trim());
    checkServerHealth();
  }

  Future<void> setAlarmTime(int hour, int minute) async {
    state = state.copyWith(
      alarmHour: hour,
      alarmMinute: minute,
    );
    _addBotMessage('Daily alarm scheduled for ${hour.toString().padLeft(2, '0')}:${minute.toString().padLeft(2, '0')}.');
    try {
      final uri = Uri.parse('${state.serverUrl}/api/set-alarm-time');
      await http.post(
        uri,
        headers: _buildHeaders(isJson: true),
        body: jsonEncode({'hour': hour, 'minute': minute}),
      ).timeout(const Duration(seconds: 2));
    } catch (_) {}
  }

  void recordClap() {
    if (state.mode != BotMode.standby) return;

    final now = DateTime.now();
    _recentClaps.removeWhere((t) => now.difference(t).inMilliseconds > 2000);

    if (_recentClaps.isNotEmpty) {
      final last = _recentClaps.last;
      if (now.difference(last).inMilliseconds < 150) {
        return;
      }
    }

    _recentClaps.add(now);
    state = state.copyWith(clapCount: _recentClaps.length);

    _clapConfirmTimer?.cancel();
    _clapConfirmTimer = Timer(const Duration(milliseconds: 800), () {
      if (_recentClaps.length == 3) {
        _recentClaps.clear();
        state = state.copyWith(clapCount: 0);
        wakeUp('Detected EXACTLY 3 claps! Switching to ACTIVE mode.');
      } else {
        final count = _recentClaps.length;
        _recentClaps.clear();
        state = state.copyWith(clapCount: 0);
        _addBotMessage('Rejected: Heard $count clap(s). Wake requires exactly 3 claps.');
      }
    });
  }

  void checkVoiceWakePhrase(String phrase) {
    final clean = phrase.toLowerCase().replaceAll(RegExp(r'[^\w\s]'), '').trim();
    final wakeCommands = [
      'hello jad',
      'hi jad',
      'wakeup jad',
      'wake up jad',
      'hey jad',
    ];
    final isWake = wakeCommands.any((cmd) => clean.contains(cmd)) || RegExp(r'\bjad\b').hasMatch(clean);

    if (isWake) {
      wakeUp('Wake command detected: "$phrase"');
    } else {
      _addBotMessage('Ignored in STANDBY: "$phrase". Say "Hello, Jad", "Hi, Jad", "Wakeup, Jad", "Hey, Jad", or "Jad".');
    }
  }

  void wakeUp(String triggerReason) {
    state = state.copyWith(
      mode: BotMode.active,
      activity: AgentActivity.speaking,
      lastMessage: 'Hello Boss, JAD is awake. How can I help you?',
      clapCount: 0,
    );

    _addBotMessage('⚡ [WAKE EVENT]: $triggerReason');
    _addBotMessage('Hello Boss, JAD is awake. How can I help you?');

    resetInactivityTimer();
    _notifyBackend('/api/wake');

    Future.delayed(const Duration(seconds: 2), () {
      if (state.mode == BotMode.active) {
        state = state.copyWith(activity: AgentActivity.listening);
      }
    });
  }

  void goToSleep([String reason = 'Command received: "Jad, go to sleep"']) {
    _inactivityTimer?.cancel();
    state = state.copyWith(
      mode: BotMode.standby,
      activity: AgentActivity.idle,
      lastMessage: 'Standby... Say "Hello, Jad", "Hi, Jad", "Wakeup, Jad", "Hey, Jad", or "Jad".',
      clapCount: 0,
    );

    _addBotMessage('🌙 [SLEEP EVENT]: $reason');
    _addBotMessage('JAD is entering standby mode now.');

    _notifyBackend('/api/sleep');
  }

  void triggerAlarm() {
    state = state.copyWith(
      mode: BotMode.alarm,
      activity: AgentActivity.ringing,
      lastMessage: '🌅 ALARM RINGING! Good morning Boss!',
    );
    _addBotMessage('🚨 ALARM TRIGGERED! Time to wake up!');
    _notifyBackend('/api/test-alarm');
  }

  void dismissAlarm() {
    state = state.copyWith(
      mode: BotMode.active,
      activity: AgentActivity.speaking,
      lastMessage: 'Alarm dismissed. Have a productive morning!',
    );
    _addBotMessage('Alarm dismissed. Switching to active assistant mode.');
    resetInactivityTimer();
    _notifyBackend('/api/stop-alarm');
  }

  Future<void> sendUserMessage(String text) async {
    final trimmed = text.trim();
    if (trimmed.isEmpty) return;

    final lower = trimmed.toLowerCase().replaceAll(RegExp(r'[^\w\s]'), '');
    if (lower.contains('hey hero go to sleep') || lower == 'go to sleep' || lower == 'sleep') {
      _addUserMessage(trimmed);
      goToSleep('Voice command: "go to sleep"');
      return;
    }

    if (state.mode == BotMode.standby) {
      _addUserMessage(trimmed);
      checkVoiceWakePhrase(trimmed);
      return;
    }

    _addUserMessage(trimmed);
    resetInactivityTimer();
    state = state.copyWith(activity: AgentActivity.thinking);

    try {
      final uri = Uri.parse('${state.serverUrl}/api/chat');
      final res = await http.post(
        uri,
        headers: _buildHeaders(isJson: true),
        body: jsonEncode({'message': trimmed}),
      ).timeout(const Duration(seconds: 6));

      if (res.statusCode == 200) {
        final data = jsonDecode(res.body) as Map<String, dynamic>;
        final reply = data['reply'] as String? ?? 'Command processed.';
        _addBotMessage(reply);
        state = state.copyWith(activity: AgentActivity.speaking);
        Future.delayed(const Duration(seconds: 2), () {
          if (state.mode == BotMode.active) {
            state = state.copyWith(activity: AgentActivity.listening);
          }
        });
        return;
      }
    } catch (_) {}

    final reply = _generateLocalReply(trimmed);
    await Future.delayed(const Duration(milliseconds: 400));
    _addBotMessage(reply);
    state = state.copyWith(activity: AgentActivity.speaking);
    Future.delayed(const Duration(seconds: 2), () {
      if (state.mode == BotMode.active) {
        state = state.copyWith(activity: AgentActivity.listening);
      }
    });
  }

  String _generateLocalReply(String query) {
    final q = query.toLowerCase();
    if (q.contains('news') || q.contains('headlines')) {
      return 'Live news feeds are currently unavailable because the JAD backend is offline.';
    } else if (q.contains('weather') || q.contains('temperature')) {
      return 'Live weather telemetry is currently unavailable while offline. Connect to the JAD backend server for updates.';
    } else if (q.contains('alarm') || q.contains('wake up time')) {
      return 'Your next daily alarm is set for ${state.alarmHour.toString().padLeft(2, '0')}:${state.alarmMinute.toString().padLeft(2, '0')}.';
    } else if (q.contains('who are you') || q.contains('hero')) {
      return 'I am JAD, your autonomous AI morning assistant and smart agent.';
    } else {
      return 'Backend server unreachable. Command "$query" could not be processed remotely.';
    }
  }

  void _addUserMessage(String text) {
    final msg = ChatMessage(
      sender: 'user',
      text: text,
      timestamp: DateTime.now(),
    );
    state = state.copyWith(
      transcript: [...state.transcript, msg],
    );
  }

  void _addBotMessage(String text) {
    final msg = ChatMessage(
      sender: 'bot',
      text: text,
      timestamp: DateTime.now(),
    );
    state = state.copyWith(
      transcript: [...state.transcript, msg],
      lastMessage: text,
    );
  }

  Future<void> _notifyBackend(String path) async {
    try {
      final uri = Uri.parse('${state.serverUrl}$path');
      await http.post(uri, headers: _buildHeaders()).timeout(const Duration(seconds: 2));
    } catch (_) {}
  }
}

final botStateProvider = NotifierProvider<BotNotifier, BotStatusState>(BotNotifier.new);
