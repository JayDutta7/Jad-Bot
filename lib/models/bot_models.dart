enum BotMode {
  standby,
  active,
  alarm,
}

enum AgentActivity {
  idle,
  listening,
  thinking,
  speaking,
  ringing,
}

class ChatMessage {
  final String sender; // 'user' or 'bot'
  final String text;
  final DateTime timestamp;

  ChatMessage({
    required this.sender,
    required this.text,
    DateTime? timestamp,
  }) : timestamp = timestamp ?? DateTime.now();

  factory ChatMessage.fromJson(Map<String, dynamic> json) {
    return ChatMessage(
      sender: json['sender'] as String? ?? 'bot',
      text: json['text'] as String? ?? '',
      timestamp: DateTime.tryParse(json['timestamp'] as String? ?? '') ?? DateTime.now(),
    );
  }

  Map<String, dynamic> toJson() => {
    'sender': sender,
    'text': text,
    'timestamp': timestamp.toIso8601String(),
  };
}

class WeatherInfo {
  final String location;
  final String temperature;
  final String condition;
  final String spokenText;

  const WeatherInfo({
    this.location = 'Kolkata, IN',
    this.temperature = '28°C',
    this.condition = 'Clear Sky',
    this.spokenText = 'Currently 28 degrees with clear skies in Kolkata.',
  });
}

class BotStatusState {
  final BotMode mode;
  final AgentActivity activity;
  final String lastMessage;
  final List<ChatMessage> transcript;
  final int clapCount;
  final bool isConnected;
  final String serverUrl;
  final int alarmHour;
  final int alarmMinute;
  final int secondsToAlarm;
  final WeatherInfo weather;

  const BotStatusState({
    this.mode = BotMode.standby,
    this.activity = AgentActivity.idle,
    this.lastMessage = 'Standby... Say "Hello, Jad", "Hi, Jad", "Wakeup, Jad", "Hey, Jad", or "Jad".',
    this.transcript = const [],

    this.clapCount = 0,
    this.isConnected = false,
    this.serverUrl = 'http://10.0.2.2:8000',
    this.alarmHour = 6,
    this.alarmMinute = 30,
    this.secondsToAlarm = 23400,
    this.weather = const WeatherInfo(),
  });

  BotStatusState copyWith({
    BotMode? mode,
    AgentActivity? activity,
    String? lastMessage,
    List<ChatMessage>? transcript,
    int? clapCount,
    bool? isConnected,
    String? serverUrl,
    int? alarmHour,
    int? alarmMinute,
    int? secondsToAlarm,
    WeatherInfo? weather,
  }) {
    return BotStatusState(
      mode: mode ?? this.mode,
      activity: activity ?? this.activity,
      lastMessage: lastMessage ?? this.lastMessage,
      transcript: transcript ?? this.transcript,
      clapCount: clapCount ?? this.clapCount,
      isConnected: isConnected ?? this.isConnected,
      serverUrl: serverUrl ?? this.serverUrl,
      alarmHour: alarmHour ?? this.alarmHour,
      alarmMinute: alarmMinute ?? this.alarmMinute,
      secondsToAlarm: secondsToAlarm ?? this.secondsToAlarm,
      weather: weather ?? this.weather,
    );
  }
}
